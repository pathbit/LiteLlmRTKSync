import { isDeepStrictEqual } from 'node:util';
import smol from './smol-toml.cjs';

const fail = format => {
  throw Object.assign(new Error('Invalid or ambiguous MCP ' + format.toUpperCase() + ' configuration.'), {
    code: 'E_MCP_CONFIG',
  });
};
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const newline = text => text.match(/\r?\n/)?.[0] || '\n';
const lineEnd = (text, start) => {
  const end = text.indexOf('\n', start);
  return end < 0 ? text.length : end > start && text[end - 1] === '\r' ? end - 1 : end;
};
const lineStart = (text, start) => text.lastIndexOf('\n', start - 1) + 1;
const horizontal = character => character === ' ' || character === '\t';
const startsWith = (path, prefix) => prefix.every((part, index) => path[index] === part);

function applyEdits(text, edits) {
  for (const { start, end, value } of edits.sort((a, b) => b.start - a.start)) {
    text = text.slice(0, start) + value + text.slice(end);
  }
  return text;
}

function parseJson(text, format) {
  if (typeof text !== 'string') fail(format);
  let position = text.startsWith('\uFEFF') ? 1 : 0;
  const comments = [];
  const token = /"(?:[^"\\\x00-\x1F]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null/y;

  function trivia() {
    while (position < text.length) {
      if (' \t\n\r'.includes(text[position])) { position++; continue; }
      if (format !== 'jsonc' || text[position] !== '/') break;
      const start = position;
      if (text[position + 1] === '/') position = lineEnd(text, position + 2);
      else if (text[position + 1] === '*') {
        const close = text.indexOf('*/', position + 2);
        if (close < 0) fail(format);
        position = close + 2;
      } else break;
      comments.push({ start, end: position });
    }
  }

  function scalar() {
    const start = position;
    token.lastIndex = position;
    const match = token.exec(text);
    if (!match) fail(format);
    position = token.lastIndex;
    return { start, end: position, value: JSON.parse(match[0]) };
  }

  function sequence(depth) {
    // Refuse excessive nesting before it can exhaust the JS call stack.
    if (depth > 512) fail(format);
    const start = position;
    const isObject = text[position++] === '{';
    const closeToken = isObject ? '}' : ']';
    const properties = new Map();
    const values = [];
    trivia();
    while (text[position] !== closeToken) {
      const propertyStart = position;
      let name;
      if (isObject) {
        if (text[position] !== '"') fail(format);
        name = scalar().value;
        if (properties.has(name)) fail(format);
        trivia();
        if (text[position++] !== ':') fail(format);
        trivia();
      }
      const node = ['{', '['].includes(text[position]) ? sequence(depth + 1) : scalar();
      const property = { start: propertyStart, end: node.end, node, comma: null };
      if (isObject) properties.set(name, property);
      else values.push(node.value);
      trivia();
      if (text[position] === closeToken) break;
      if (text[position] !== ',') fail(format);
      property.comma = position++;
      trivia();
      if (text[position] === closeToken && format === 'json') fail(format);
    }
    const close = position++;
    const value = isObject
      ? Object.fromEntries([...properties].map(([name, { node }]) => [name, node.value]))
      : values;
    return { start, end: position, close, properties: isObject ? properties : null, value };
  }

  trivia();
  const root = ['{', '['].includes(text[position]) ? sequence(0) : scalar();
  trivia();
  if (position !== text.length) fail(format);
  return { root, comments };
}

export function parseUniqueJson(text) {
  return parseJson(text, 'json').root.value;
}

function jsonConfig(text, format, key) {
  const { root, comments } = parseJson(text, format);
  let target = root;
  let depth = 0;
  while (depth < key.length) {
    if (!target.properties) fail(format);
    const child = target.properties.get(key[depth]);
    if (!child) break;
    target = child.node;
    depth++;
  }
  if (!target.properties) fail(format);
  const properties = depth === key.length ? target.properties : new Map();

  function entryText(id) {
    const property = properties.get(id);
    if (!property) return null;
    const siblings = [...properties.values()];
    const next = siblings[siblings.indexOf(property) + 1]?.start ?? target.close;
    const limit = Math.min(lineEnd(text, property.end), next);
    const trailing = comments.filter(comment => comment.start >= property.end && comment.start < limit);
    return JSON.stringify([text.slice(property.start, property.end), ...trailing.map(comment => text.slice(comment.start, comment.end))]);
  }

  function add(id, value) {
    const eol = newline(text);
    const nested = key.slice(depth).concat(id);
    for (const name of nested.slice(1).reverse()) value = { [name]: value };
    const siblings = [...target.properties.values()];
    const last = siblings.at(-1);
    const statement = JSON.stringify(nested[0]) + ': ';
    const trailingComma = last?.comma != null ? ',' : '';
    const closingLine = lineStart(text, target.close);
    const closingIndent = text.slice(closingLine, target.close);
    const edits = [];
    if (/^[ \t]*$/.test(closingIndent) && closingLine > target.start) {
      if (last && last.comma === null) edits.push({ start: last.end, end: last.end, value: ',' });
      const first = siblings[0]?.start;
      const existingIndent = first === undefined ? null : text.slice(lineStart(text, first), first);
      const indent = existingIndent !== null && /^[ \t]+$/.test(existingIndent)
        ? existingIndent
        : closingIndent + '  ';
      const render = JSON.stringify(value, null, 2).replaceAll('\n', eol + indent);
      edits.push({ start: closingLine, end: closingLine, value: indent + statement + render + trailingComma + eol });
    } else {
      const hasComments = comments.some(comment => comment.start >= (last?.end ?? target.start) && comment.start < target.close);
      if (hasComments && last && last.comma === null) {
        edits.push({ start: last.end, end: last.end, value: ',' });
      }
      const position = hasComments ? target.close : last ? (last.comma === null ? last.end : last.comma + 1) : target.start + 1;
      const prefix = hasComments || !last ? '' : last.comma === null ? ', ' : ' ';
      const render = JSON.stringify(value);
      edits.push({ start: position, end: position, value: prefix + statement + render + trailingComma });
    }
    return applyEdits(text, edits);
  }

  function replace(id, value) {
    const previous = properties.get(id);
    if (!previous) return value === null ? text : add(id, value);
    const span = previous.node;
    if (comments.some(comment => comment.start >= previous.start && comment.end <= previous.end)) fail(format);
    const siblings = [...properties.values()];
    const preceding = siblings[siblings.indexOf(previous) - 1];
    const limit = Math.min(lineEnd(text, previous.end), siblings[siblings.indexOf(previous) + 1]?.start ?? target.close);
    if (comments.some(comment => comment.start >= previous.end && comment.start < limit)) fail(format);
    if (value === null) {
      const comma = previous.comma ?? preceding?.comma;
      const propertyLine = lineStart(text, previous.start);
      const propertyEnd = previous.comma === null ? previous.end : previous.comma + 1;
      const afterLine = lineEnd(text, propertyEnd);
      const ownLine = /^[ \t]*$/.test(text.slice(propertyLine, previous.start))
        && /^[ \t]*$/.test(text.slice(propertyEnd, afterLine)) && afterLine < text.length
        && !comments.some(comment => comment.start >= propertyLine && comment.start < afterLine);
      let start = ownLine ? propertyLine : previous.start;
      if (!ownLine && Number.isInteger(preceding?.comma) && text.slice(preceding.comma + 1, start) === ' ') {
        start = preceding.comma + 1;
      }
      const end = ownLine ? afterLine + (text[afterLine] === '\r' ? 2 : 1) : previous.end;
      const edits = [{ start, end, value: '' }];
      if (comma !== null && comma !== undefined && (comma < start || comma >= end)) {
        edits.push({ start: comma, end: comma + 1, value: '' });
      }
      return applyEdits(text, edits);
    }
    const eol = newline(text);
    const indent = /^[ \t]*/.exec(text.slice(lineStart(text, previous.start), previous.start))[0];
    const multiline = text.slice(span.start, span.end).includes('\n');
    const rendered = JSON.stringify(value, null, multiline ? 2 : 0).replaceAll('\n', eol + indent);
    return applyEdits(text, [{ start: span.start, end: span.end, value: rendered }]);
  }

  return {
    document: root.value,
    entries: new Map([...properties].map(([id, { node }]) => [id, node.value])),
    entryText,
    replace,
  };
}


function tomlStringEnd(text, start) {
  const quote = text[start];
  const multiline = text.startsWith(quote.repeat(3), start);
  let cursor = start + (multiline ? 3 : 1);
  while (cursor < text.length) {
    if (quote === '"' && text[cursor] === '\\') { cursor += 2; continue; }
    if (text[cursor] === quote && !multiline) return cursor + 1;
    if (text.startsWith(quote.repeat(3), cursor)) {
      while (text[cursor] === quote) cursor++;
      return cursor;
    }
    cursor++;
  }
  fail('toml');
}

function tomlKeyAt(text, start) {
  const path = [];
  let cursor = start;
  while (true) {
    while (horizontal(text[cursor])) cursor++;
    const from = cursor;
    if (['"', "'"].includes(text[cursor])) cursor = tomlStringEnd(text, cursor);
    else {
      const bare = /[A-Za-z0-9_-]+/y;
      bare.lastIndex = cursor;
      if (!bare.exec(text)) fail('toml');
      cursor = bare.lastIndex;
    }
    const token = text.slice(from, cursor);
    try { path.push(Object.keys(smol.parse(token + ' = true'))[0]); }
    catch { fail('toml'); }
    while (horizontal(text[cursor])) cursor++;
    if (text[cursor] !== '.') return { path, end: cursor };
    cursor++;
  }
}

function tomlValueAt(text, start, inline = false) {
  const delimiters = [];
  let cursor = start, end = start, hasComment = false;
  while (cursor < text.length) {
    const character = text[cursor];
    if (!delimiters.length && ('#\r\n'.includes(character) || inline && ',}'.includes(character))) break;
    if (character === '#') {
      hasComment = true;
      cursor = lineEnd(text, cursor);
      continue;
    }
    if (['"', "'"].includes(character)) {
      cursor = tomlStringEnd(text, cursor);
      end = cursor;
      continue;
    }
    if (character === '[' || character === '{') delimiters.push(character);
    if (character === ']' || character === '}') {
      if (delimiters.pop() !== (character === ']' ? '[' : '{')) fail('toml');
    }
    cursor++;
    if (!' \t\r\n'.includes(character)) end = cursor;
  }
  if (end === start || delimiters.length) fail('toml');
  return { end, hasComment };
}

function tomlStatements(text) {
  const records = [];
  let cursor = text.startsWith('\uFEFF') ? 1 : 0;
  let section = [];
  while (cursor < text.length) {
    const start = cursor;
    while (horizontal(text[cursor])) cursor++;
    if (cursor === text.length) break;
    if ('#\r\n'.includes(text[cursor])) {
      cursor = lineEnd(text, cursor);
      if (text[cursor] === '\r') cursor++;
      if (text[cursor] === '\n') cursor++;
      continue;
    }
    let path, valueStart, valueEnd, hasComment = false, arrayTable = false;
    if (text[cursor] === '[') {
      arrayTable = text.startsWith('[[', cursor);
      const header = tomlKeyAt(text, cursor + (arrayTable ? 2 : 1));
      const closer = arrayTable ? ']]' : ']';
      if (!text.startsWith(closer, header.end)) fail('toml');
      path = section = header.path;
      cursor = header.end + closer.length;
    } else {
      const key = tomlKeyAt(text, cursor);
      if (text[key.end] !== '=') fail('toml');
      valueStart = key.end + 1;
      while (horizontal(text[valueStart])) valueStart++;
      const span = tomlValueAt(text, valueStart);
      valueEnd = span.end;
      hasComment = span.hasComment;
      cursor = valueEnd;
      path = section.concat(key.path);
    }
    while (horizontal(text[cursor])) cursor++;
    const end = lineEnd(text, cursor);
    if (text[cursor] === '#') hasComment = true;
    else if (cursor !== end) fail('toml');
    cursor = end;
    if (text[cursor] === '\r') cursor++;
    if (text[cursor] === '\n') cursor++;
    records.push({ path, start, end: cursor, valueStart, valueEnd, hasComment, arrayTable });
  }
  return records;
}

function tomlInlineTable(text, start, end) {
  if (text[start] !== '{' || text[end - 1] !== '}') fail('toml');
  const close = end - 1;
  const properties = [];
  let cursor = start + 1;
  while (cursor < close) {
    while (horizontal(text[cursor])) cursor++;
    if (cursor === close) break;
    const propertyStart = cursor;
    const key = tomlKeyAt(text, cursor);
    if (text[key.end] !== '=') fail('toml');
    const valueStart = key.end + 1;
    cursor = valueStart;
    while (horizontal(text[cursor])) cursor++;
    const span = tomlValueAt(text, cursor, true);
    const valueEnd = span.end;
    const property = { key: key.path, start: propertyStart, end: valueEnd, valueStart: cursor, hasComment: span.hasComment, comma: null };
    cursor = valueEnd;
    while (horizontal(text[cursor])) cursor++;
    if (text[cursor] === ',') property.comma = cursor++;
    else if (cursor !== close) fail('toml');
    properties.push(property);
  }
  return properties;
}

function tomlInlineProperties(text, source, tail) {
  let start = source.valueStart, end = source.valueEnd;
  for (const part of tail) {
    const properties = tomlInlineTable(text, start, end);
    const entry = properties.find(property => property.key[0] === part);
    if (!entry || entry.key.length !== 1) fail('toml');
    start = entry.valueStart;
    end = entry.end;
  }
  return { close: end - 1, properties: tomlInlineTable(text, start, end) };
}

function tomlInline(value) {
  if (typeof value === 'string') return JSON.stringify(value).replaceAll('\x7F', '\\u007f');
  if (typeof value === 'number' && Number.isFinite(value) || typeof value === 'boolean') return String(value);
  if (Array.isArray(value)) return '[ ' + value.map(tomlInline).join(', ') + ' ]';
  if (object(value)) return '{ ' + Object.entries(value).map(([name, item]) => (
    tomlInline(name) + ' = ' + tomlInline(item)
  )).join(', ') + ' }';
  fail('toml');
}

function normalizeToml(value) {
  if (Array.isArray(value)) return value.map(normalizeToml);
  if (object(value) && Object.getPrototypeOf(value) === null) {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, normalizeToml(item)]));
  }
  return value;
}

function tomlConfig(text, key) {
  // The parser establishes syntax. Offsets only choose the regions to edit.
  let document;
  try { document = normalizeToml(smol.parse(text, { integersAsBigInt: 'asNeeded' })); }
  catch { fail('toml'); }
  let namespace = document;
  for (const part of key) {
    if (!object(namespace)) fail('toml');
    if (!Object.hasOwn(namespace, part)) { namespace = {}; break; }
    namespace = namespace[part];
  }
  if (!object(namespace)) fail('toml');
  const entries = new Map(Object.entries(namespace));
  const statements = tomlStatements(text);
  const inline = statements.find(statement => statement.valueStart !== undefined && startsWith(key, statement.path));
  const related = id => statements.filter(statement => startsWith(statement.path, key.concat(id)));

  function recordSpans(records) {
    const spans = [];
    let previous;
    for (const record of records) {
      const last = spans.at(-1);
      if (last && statements[statements.indexOf(previous) + 1] === record) {
        last.hasComment ||= text.slice(last.end, record.start).includes('#') || record.hasComment;
        last.end = record.end;
      } else spans.push({ start: record.start, end: record.end, hasComment: record.hasComment });
      previous = record;
    }
    return spans;
  }

  function entryText(id) {
    if (!entries.has(id)) return null;
    if (inline) {
      const { properties } = tomlInlineProperties(text, inline, key.slice(inline.path.length));
      const found = properties.filter(property => property.key[0] === id);
      if (found.length) return JSON.stringify(found.map(property => text.slice(property.start, property.end)));
      fail('toml');
    }
    const records = related(id);
    if (!records.length) fail('toml');
    return JSON.stringify(recordSpans(records).map(span => text.slice(span.start, span.end)));
  }

  function replaceInline(id, value) {
    const { close, properties } = tomlInlineProperties(text, inline, key.slice(inline.path.length));
    const positions = properties.filter(property => property.key[0] === id);
    if (positions.length > 1 || positions.some(property => property.key.length !== 1 || property.hasComment)) fail('toml');
    const previous = positions[0];
    if (!previous) {
      if (entries.has(id)) fail('toml');
      if (value === null) return text;
      const last = properties.at(-1);
      const position = last ? last.comma === null ? last.end : last.comma + 1 : close;
      const insertion = (last && last.comma === null ? ', ' : ' ') + tomlInline(id) + ' = ' + tomlInline(value);
      return applyEdits(text, [{ start: position, end: position, value: insertion }]);
    }
    if (value !== null) {
      return applyEdits(text, [{ start: previous.valueStart, end: previous.end, value: tomlInline(value) }]);
    }
    const preceding = properties[properties.indexOf(previous) - 1];
    const comma = previous.comma ?? preceding?.comma;
    const start = Number.isInteger(preceding?.comma) && text.slice(preceding.comma + 1, previous.start) === ' '
      ? preceding.comma + 1
      : previous.start;
    const edits = [{ start, end: previous.end, value: '' }];
    if (comma !== null && comma !== undefined) edits.push({ start: comma, end: comma + 1, value: '' });
    return applyEdits(text, edits);
  }

  function replace(id, value) {
    if (inline) return replaceInline(id, value);
    const records = related(id);
    if (entries.has(id) && !records.length) fail('toml');
    const spans = recordSpans(records);
    if (records.some(record => record.arrayTable) || spans.some(span => span.hasComment)) fail('toml');
    const stripped = applyEdits(text, spans.map(span => ({ start: span.start, end: span.end, value: '' })));
    if (value === null) return stripped;
    const eol = newline(text);
    let addition;
    try {
      const nested = key.concat(id).reduceRight((next, part) => ({ [part]: next }), value);
      addition = smol.stringify(nested).replaceAll('\n', eol);
    } catch { fail('toml'); }
    const boundary = stripped === '\uFEFF' || stripped === '' || stripped.endsWith('\n') ? '' : eol;
    return stripped + boundary + addition;
  }

  return { document, entries, entryText, replace };
}

function outsideNamespace(document, path) {
  if (!path.length) return {};
  const [part, ...rest] = path;
  if (!Object.hasOwn(document, part)) return document;
  const remainder = { ...document };
  const child = rest.length ? outsideNamespace(document[part], rest) : null;
  if (child && Object.keys(child).length) remainder[part] = child;
  else delete remainder[part];
  return remainder;
}

function resolveNamespace(text, format, key, allowBare) {
  if (!allowBare || format === 'toml' || key.length !== 1) return key;
  const { root } = parseJson(text, format);
  if (!root.properties) fail(format);
  if (!root.properties.size || root.properties.has(key[0])) return key;
  for (const { node: { value } } of root.properties.values()) {
    if (!object(value)) fail(format);
    const command = typeof value.command === 'string' && Boolean(value.command.trim());
    const url = typeof value.url === 'string' && Boolean(value.url.trim());
    const types = command ? ['stdio', 'local'] : ['http', 'sse'];
    if (command === url || Object.hasOwn(value, 'type') && !types.includes(value.type)) fail(format);
  }
  return [];
}

export function openMcpConfig(content, format, key, { allowBare = false } = {}) {
  if (!['json', 'jsonc', 'toml'].includes(format)) fail('config');
  if (!Array.isArray(key) || !key.length || key.some(part => typeof part !== 'string' || !part)) fail(format);
  if (content !== null && typeof content !== 'string') fail(format);
  const original = content ?? (format === 'toml' ? '' : '{\n}\n');
  const namespace = resolveNamespace(original, format, key, allowBare);
  const inspect = format === 'toml' ? text => tomlConfig(text, namespace) : text => jsonConfig(text, format, namespace);
  const first = inspect(original);

  function update(changes) {
    if (!(changes instanceof Map)) fail(format);
    let output = original, previous = first;
    for (const [id, value] of changes) {
      if (typeof id !== 'string' || !id || value !== null && !object(value)) fail(format);
      if (value === null ? !previous.entries.has(id) : isDeepStrictEqual(previous.entries.get(id), value)) continue;
      const expected = new Map(previous.entries);
      if (value === null) expected.delete(id);
      else expected.set(id, value);
      const revised = previous.replace(id, value);
      const result = inspect(revised);
      // A second parse prevents a local edit from changing the meaning of other
      // settings, including TOML tables whose scopes depend on adjacent headers.
      if (!isDeepStrictEqual(result.entries, expected)
        || !isDeepStrictEqual(outsideNamespace(result.document, namespace), outsideNamespace(previous.document, namespace))) fail(format);
      previous = result;
      output = revised;
    }
    return output === original ? content ?? '' : output;
  }

  return { entries: new Map(first.entries), entryText: first.entryText, update };
}
