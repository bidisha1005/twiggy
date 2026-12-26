import { buildAuthHeaders } from './api';
import type { ChatActionPayload, SseEvent, SseEventName } from './types';

const VALID_EVENTS = new Set<SseEventName>([
  'text_delta',
  'tool_start',
  'tool_end',
  'recommendations',
  'cart',
  'preview',
  'order',
  'error',
  'done',
]);

export interface StreamChatOptions {
  message?: string;
  action?: ChatActionPayload;
  conversationId?: string;
  signal?: AbortSignal;
  onEvent: (event: SseEvent) => void;
  onConnectionError?: () => void;
}

export function parseSseBlock(block: string): SseEvent | null {
  const lines = block.split('\n');
  let id: string | undefined;
  let eventName = 'text_delta';
  const dataLines: string[] = [];

  for (const line of lines) {
    if (!line || line.startsWith(':')) continue;
    const colonIdx = line.indexOf(':');
    const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
    let value = colonIdx === -1 ? '' : line.slice(colonIdx + 1);
    if (value.startsWith(' ')) value = value.slice(1);

    if (field === 'id') id = value;
    else if (field === 'event') eventName = value.trim();
    else if (field === 'data') dataLines.push(value);
  }

  if (dataLines.length === 0 && !VALID_EVENTS.has(eventName as SseEventName)) {
    return null;
  }

  const rawData = dataLines.join('\n').trim();
  let parsed: Record<string, unknown> = {};
  if (rawData) {
    try {
      const json = JSON.parse(rawData);
      parsed = json && typeof json === 'object' ? (json as Record<string, unknown>) : { text: String(json) };
    } catch {
      parsed = { text: rawData };
    }
  }

  const normalizedEvent: SseEventName = VALID_EVENTS.has(eventName as SseEventName)
    ? (eventName as SseEventName)
    : 'text_delta';

  return { id, event: normalizedEvent, data: parsed };
}

export async function streamChat({
  message,
  action,
  conversationId,
  signal,
  onEvent,
  onConnectionError,
}: StreamChatOptions): Promise<void> {
  const headers = buildAuthHeaders(true, {
    'Content-Type': 'application/json',
    Accept: 'text/event-stream',
  });

  const payload: Record<string, unknown> = {};
  if (message !== undefined) payload.message = message;
  if (action !== undefined) payload.action = action;
  if (conversationId !== undefined) payload.conversation_id = conversationId;

  let res: Response;
  try {
    res = await fetch('/api/chat/stream', {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
      credentials: 'include',
      signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err;
    }
    onConnectionError?.();
    throw new Error('Could not reach Twiggy Genie. Please check your connection and try again.');
  }

  if (!res.ok) {
    let errorMessage = `Request failed (${res.status}).`;
    try {
      const json = (await res.json()) as { message?: string; detail?: string };
      errorMessage = json.message || json.detail || errorMessage;
    } catch {
      // ignore parse failure
    }
    onConnectionError?.();
    throw new Error(errorMessage);
  }

  if (!res.body) {
    onConnectionError?.();
    throw new Error('Streaming response unavailable.');
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let sawError = false;
  let sawDone = false;

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');

      let separatorIdx = buffer.indexOf('\n\n');
      while (separatorIdx !== -1) {
        const block = buffer.slice(0, separatorIdx);
        buffer = buffer.slice(separatorIdx + 2);
        const evt = parseSseBlock(block);
        if (evt) {
          if (evt.event === 'error') sawError = true;
          if (evt.event === 'done') sawDone = true;
          onEvent(evt);
        }
        separatorIdx = buffer.indexOf('\n\n');
      }
    }

    buffer += decoder.decode();
    if (buffer.trim()) {
      const evt = parseSseBlock(buffer);
      if (evt) {
        if (evt.event === 'error') sawError = true;
        if (evt.event === 'done') sawDone = true;
        onEvent(evt);
      }
    }

    if (sawError || !sawDone) {
      onConnectionError?.();
    }
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err;
    }
    onConnectionError?.();
    throw err instanceof Error ? err : new Error('Stream interrupted. Cart refreshed.');
  } finally {
    reader.releaseLock();
  }
}
