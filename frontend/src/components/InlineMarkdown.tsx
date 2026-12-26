import React from 'react';

interface InlineMarkdownProps {
  text: string;
}

const INLINE_TOKEN_PATTERN = /(\*\*[^*\n]+\*\*|__[^_\n]+__|`[^`\n]+`|\*[^*\n]+\*)/g;
const TABLE_SEP_PATTERN = /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/;
const UNORDERED_ITEM_PATTERN = /^\s*[-*•]\s+(.*)$/;
const ORDERED_ITEM_PATTERN = /^\s*(\d+)\.\s+(.*)$/;
const HEADING_PATTERN = /^\s*(#{1,6})\s+(.*)$/;
const HR_PATTERN = /^\s*([-*_])\1{2,}\s*$/;

/** Render inline **bold**, *italic*, and `code` spans as pure React nodes (no raw HTML). */
function renderInline(text: string): React.ReactNode[] {
  const parts = text.split(INLINE_TOKEN_PATTERN);
  return parts.map((part, idx) => {
    if (
      ((part.startsWith('**') && part.endsWith('**')) ||
        (part.startsWith('__') && part.endsWith('__'))) &&
      part.length > 4
    ) {
      return (
        <strong key={idx} className="font-semibold text-ink">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded bg-canvas px-1 py-0.5 font-mono text-[0.88em] text-ink"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith('*') && part.endsWith('*') && part.length > 2) {
      return (
        <em key={idx} className="italic">
          {part.slice(1, -1)}
        </em>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

function splitTableRow(line: string): string[] {
  let trimmed = line.trim();
  if (trimmed.startsWith('|')) trimmed = trimmed.slice(1);
  if (trimmed.endsWith('|')) trimmed = trimmed.slice(0, -1);
  return trimmed.split('|').map((cell) => cell.trim());
}

function parseAlignments(separatorLine: string): Array<'left' | 'center' | 'right'> {
  return splitTableRow(separatorLine).map((cell) => {
    const starts = cell.startsWith(':');
    const ends = cell.endsWith(':');
    if (starts && ends) return 'center';
    if (ends) return 'right';
    return 'left';
  });
}

const ALIGN_CLASS: Record<'left' | 'center' | 'right', string> = {
  left: 'text-left',
  center: 'text-center',
  right: 'text-right',
};

/**
 * Safe, zero-dependency block + inline Markdown renderer (no dangerouslySetInnerHTML).
 * Supports GFM tables, headings, bullet/numbered lists, blockquotes, horizontal rules,
 * fenced code blocks, paragraphs, and inline bold/italic/code.
 */
export const InlineMarkdown: React.FC<InlineMarkdownProps> = ({ text }) => {
  const lines = text.replace(/\r\n/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Skip blank lines
    if (!line.trim()) {
      i += 1;
      continue;
    }

    // Fenced code block
    if (line.trim().startsWith('```')) {
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1; // consume closing fence
      blocks.push(
        <pre
          key={`code-${i}`}
          className="overflow-x-auto rounded-xl border border-line bg-canvas p-3 font-mono text-xs leading-relaxed text-ink"
        >
          <code>{codeLines.join('\n')}</code>
        </pre>,
      );
      continue;
    }

    // GFM Table: header row containing '|' followed by separator row
    if (
      line.includes('|') &&
      i + 1 < lines.length &&
      TABLE_SEP_PATTERN.test(lines[i + 1])
    ) {
      const headers = splitTableRow(line);
      const alignments = parseAlignments(lines[i + 1]);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes('|')) {
        rows.push(splitTableRow(lines[i]));
        i += 1;
      }
      blocks.push(
        <div
          key={`tbl-${i}`}
          className="overflow-x-auto rounded-xl border border-line bg-surface"
        >
          <table className="w-full border-collapse text-xs">
            <thead className="bg-canvas text-ink">
              <tr>
                {headers.map((header, colIdx) => (
                  <th
                    key={colIdx}
                    className={`whitespace-nowrap border-b border-line px-3 py-2 font-semibold ${ALIGN_CLASS[alignments[colIdx] ?? 'left']}`}
                  >
                    {renderInline(header)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {rows.map((row, rowIdx) => (
                <tr key={rowIdx} className="hover:bg-canvas/50">
                  {headers.map((_, colIdx) => (
                    <td
                      key={colIdx}
                      className={`px-3 py-2 align-top text-ink ${ALIGN_CLASS[alignments[colIdx] ?? 'left']}`}
                    >
                      {renderInline(row[colIdx] ?? '')}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    // Heading
    const headingMatch = line.match(HEADING_PATTERN);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const content = renderInline(headingMatch[2]);
      const cls =
        level <= 2
          ? 'text-base font-bold text-ink'
          : level === 3
            ? 'text-sm font-bold text-ink'
            : 'text-xs font-semibold uppercase tracking-wide text-ink-muted';
      blocks.push(
        <p key={`h-${i}`} className={cls}>
          {content}
        </p>,
      );
      i += 1;
      continue;
    }

    // Horizontal rule
    if (HR_PATTERN.test(line)) {
      blocks.push(<hr key={`hr-${i}`} className="border-line" />);
      i += 1;
      continue;
    }

    // Blockquote
    if (line.trim().startsWith('>')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        quoteLines.push(lines[i].replace(/^\s*>\s?/, ''));
        i += 1;
      }
      blocks.push(
        <blockquote
          key={`bq-${i}`}
          className="border-l-2 border-brand-500 bg-canvas/60 py-1.5 pl-3 pr-2 text-xs italic text-ink-muted"
        >
          {quoteLines.map((qLine, qIdx) => (
            <React.Fragment key={qIdx}>
              {qIdx > 0 && <br />}
              {renderInline(qLine)}
            </React.Fragment>
          ))}
        </blockquote>,
      );
      continue;
    }

    // Unordered list
    if (UNORDERED_ITEM_PATTERN.test(line)) {
      const items: string[] = [];
      while (i < lines.length) {
        const match = lines[i].match(UNORDERED_ITEM_PATTERN);
        if (!match) break;
        items.push(match[1]);
        i += 1;
      }
      blocks.push(
        <ul key={`ul-${i}`} className="list-disc space-y-1 pl-5">
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ul>,
      );
      continue;
    }

    // Ordered list
    if (ORDERED_ITEM_PATTERN.test(line)) {
      const items: string[] = [];
      let startNum = 1;
      const firstMatch = line.match(ORDERED_ITEM_PATTERN);
      if (firstMatch) startNum = Number(firstMatch[1]) || 1;
      while (i < lines.length) {
        const match = lines[i].match(ORDERED_ITEM_PATTERN);
        if (!match) break;
        items.push(match[2]);
        i += 1;
      }
      blocks.push(
        <ol key={`ol-${i}`} start={startNum} className="list-decimal space-y-1 pl-5">
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ol>,
      );
      continue;
    }

    // Paragraph (gather consecutive plain lines until a blank line or block starter)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const cur = lines[i];
      if (
        !cur.trim() ||
        cur.trim().startsWith('```') ||
        cur.trim().startsWith('>') ||
        HEADING_PATTERN.test(cur) ||
        HR_PATTERN.test(cur) ||
        UNORDERED_ITEM_PATTERN.test(cur) ||
        ORDERED_ITEM_PATTERN.test(cur) ||
        (cur.includes('|') && i + 1 < lines.length && TABLE_SEP_PATTERN.test(lines[i + 1]))
      ) {
        break;
      }
      paraLines.push(cur);
      i += 1;
    }
    blocks.push(
      <p key={`p-${i}`}>
        {paraLines.map((pLine, pIdx) => (
          <React.Fragment key={pIdx}>
            {pIdx > 0 && <br />}
            {renderInline(pLine)}
          </React.Fragment>
        ))}
      </p>,
    );
  }

  return <div className="space-y-2.5">{blocks}</div>;
};
