import React, { useState } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Loader2,
  Wrench,
  XCircle,
} from 'lucide-react';
import type { ToolTraceEntry } from '../lib/types';

interface ToolTraceProps {
  traces: ToolTraceEntry[];
}

export const ToolTrace: React.FC<ToolTraceProps> = ({ traces }) => {
  const [open, setOpen] = useState(false);

  if (!traces.length) return null;

  const runningCount = traces.filter((t) => t.status === 'running').length;
  const errorCount = traces.filter((t) => t.status === 'error').length;

  return (
    <div className="mb-2">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        aria-expanded={open}
        data-testid="tool-trace-toggle"
        className="inline-flex items-center gap-1.5 rounded-full border border-line bg-canvas px-2.5 py-1 text-[11px] font-medium text-ink-muted hover:border-ink-subtle hover:text-ink"
      >
        {open ? (
          <ChevronDown className="h-3 w-3" aria-hidden="true" />
        ) : (
          <ChevronRight className="h-3 w-3" aria-hidden="true" />
        )}
        <Wrench className="h-3 w-3" aria-hidden="true" />
        <span>
          {runningCount > 0
            ? `Running ${traces.length} tool ${traces.length === 1 ? 'check' : 'checks'}…`
            : `Tool activity (${traces.length})${errorCount > 0 ? ` · ${errorCount} refused` : ''}`}
        </span>
      </button>

      {open && (
        <ul
          className="mt-1.5 space-y-1 rounded-xl border border-line bg-canvas/80 p-2 text-[11px]"
          aria-label="Sanitized tool activity"
        >
          {traces.map((trace) => (
            <li
              key={trace.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-surface px-2.5 py-1.5"
            >
              <div className="flex min-w-0 items-center gap-1.5">
                {trace.status === 'running' ? (
                  <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-brand-600" aria-hidden="true" />
                ) : trace.status === 'ok' ? (
                  <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-700" aria-hidden="true" />
                ) : (
                  <XCircle className="h-3.5 w-3.5 shrink-0 text-amber-700" aria-hidden="true" />
                )}
                <span className="truncate font-mono font-medium text-ink">
                  {trace.tool_name}
                </span>
                {trace.code && trace.status === 'error' && (
                  <span className="rounded bg-amber-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-amber-900">
                    {trace.code}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 text-ink-muted">
                {trace.duration_ms !== undefined && (
                  <span className="tabular-nums">{trace.duration_ms} ms</span>
                )}
                <span className="font-medium">
                  {trace.status === 'error' ? 'Refused' : trace.status === 'ok' ? 'OK' : 'Running'}
                </span>
              </div>
              {trace.summary && (
                <p className="w-full truncate text-[11px] text-ink-muted">{trace.summary}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};
