import { describe, expect, it } from 'vitest';
import { parseSseBlock } from './stream';

describe('parseSseBlock', () => {
  it('parses event id, event name, and JSON data payload', () => {
    const evt = parseSseBlock(
      'id: evt-1\nevent: text_delta\ndata: {"text":"Hello "}',
    );
    expect(evt).toEqual({
      id: 'evt-1',
      event: 'text_delta',
      data: { text: 'Hello ' },
    });
  });

  it('handles multiline data blocks and ignores SSE comments', () => {
    const evt = parseSseBlock(
      ': heartbeat\nid: evt-2\nevent: tool_end\ndata: {"tool_name":"view_cart",\ndata: "ok":true,"duration_ms":24}',
    );
    expect(evt).toEqual({
      id: 'evt-2',
      event: 'tool_end',
      data: { tool_name: 'view_cart', ok: true, duration_ms: 24 },
    });
  });

  it('falls back to raw text object if data is non-JSON', () => {
    const evt = parseSseBlock('event: text_delta\ndata: plain chunk');
    expect(evt).toEqual({
      id: undefined,
      event: 'text_delta',
      data: { text: 'plain chunk' },
    });
  });
});
