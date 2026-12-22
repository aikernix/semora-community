// Presentation only. Each span contains an unmodified slice of the original SQL.
// Wrapping hints are rendered with CSS, so neither selection nor copy rewrites SQL.
type Part = { text: string; kind?: string; wrap?: boolean }
const keywords = new Set((
  'SELECT DISTINCT AS FROM WHERE JOIN LEFT RIGHT OUTER INNER FULL CROSS NATURAL ON USING ' +
  'GROUP ORDER BY HAVING LIMIT OFFSET FETCH NEXT ROWS ONLY ASC DESC NULLS FIRST LAST ' +
  'WITH RECURSIVE UNION INTERSECT EXCEPT ALL OVER PARTITION WINDOW QUALIFY ' +
  'AND OR NOT IS NULL TRUE FALSE IN LIKE ILIKE BETWEEN EXISTS CASE WHEN THEN ELSE END ' +
  'COUNT SUM AVG MIN MAX COALESCE CAST ROUND ROW_NUMBER RANK DENSE_RANK FILTER DATE INTERVAL'
).split(' '))
const starts = new Set('SELECT FROM WHERE LEFT RIGHT INNER FULL CROSS NATURAL GROUP ORDER HAVING LIMIT OFFSET FETCH UNION INTERSECT EXCEPT QUALIFY'.split(' '))
const joins = new Set('LEFT RIGHT OUTER INNER FULL CROSS NATURAL'.split(' '))

export function sqlDisplay(sql: string): Part[] {
  // Bound DOM work for long lists of bound values.
  if (sql.length > 64_000) return [{ text: sql }]
  const tokens = /--[^\r\n]*|\/\*[\s\S]*?(?:\*\/|$)|'(?:''|\\[\s\S]|[^'\\])*'|"(?:[^"]|"")*"|\x60(?:[^\x60]|\x60\x60)*\x60|\[(?:[^\]]|\]\])*\]|\$([a-z_]\w*|)\$[\s\S]*?\$\1\$|%\(\w+\)s|%s|(?<!:):\w+|\$\d+|\?|[\p{L}_][\p{L}\p{N}_$]*|\d+(?:\.\d+)?|[()]|\s+|./giu
  const parts: Part[] = []
  const wrapClauses = sql.length > 72 && !/[\n\r]/.test(sql)
  let depth = 0, previous = ''
  for (const match of sql.matchAll(tokens)) {
    if (parts.length >= 4096) return [{ text: sql }]
    const text = match[0], word = text.toUpperCase()
    if (text === '(') depth++
    if (text === ')') depth = Math.max(0, depth - 1)
    const wrap = wrapClauses && Boolean(previous) && depth === 0 &&
      (starts.has(word) || (word === 'JOIN' && !joins.has(previous))) &&
      /\s/.test(sql[match.index! - 1])
    const kind = keywords.has(word) ? 'keyword'
      : /^(--|\/\*)/.test(text) ? 'comment'
      : /^('|\$(?!\d))/.test(text) ? 'string'
      : /^(%\(|%s|:|\$\d|\?)/i.test(text) ? 'parameter'
      : /^\d/.test(text) ? 'number' : undefined
    const last = parts.at(-1)
    if (!kind && last && !last.kind) last.text += text
    else parts.push({ text, kind, wrap })
    if (text.trim()) previous = word
  }
  return parts
}
