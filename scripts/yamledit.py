"""Comment-preserving edits to the user's YAML files (profile.yaml, answers.yaml).

set_path(file, 'caps.per_day_total', 12) changes only the lines that hold that value:
  * a scalar or inline value (`key: 5`, `key: [a, b]`, `key: {currency: KWD, monthly: 800}`) is replaced on its own line,
    keeping the line's trailing comment;
  * a key inside an inline mapping (`salary_floor.onsite.monthly`) rewrites that inline mapping;
  * a block value (a `- item` list, a list of mappings, a nested mapping) is rewritten as a block in the same style and
    indentation; comments on list items whose value is kept are carried over;
  * a numeric segment (`role_families.0.queries`) rewrites the whole list that holds it;
  * a missing key is added at the end of its parent mapping (and missing parents are created, unless create=False).
Everything else in the file, comments and blank lines included, is left byte for byte. The result is parsed again and
must equal the expected data, or the file is left untouched and ValueError is raised.
"""
import copy, json, re
from pathlib import Path

import yaml

KEY = re.compile(r'^(\s*)([A-Za-z0-9_][A-Za-z0-9_-]*|"[^"]*"|\'[^\']*\'):(?=\s|$)(.*)$')
ITEM = re.compile(r'^(\s*)-(?:\s|$)(.*)$')
PLAIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./&+'()-]*$")


CHANGE = re.compile(r'#\s*CHANGE\b[:\s]*(.*)$')   # marks an example value in profile.yaml that the user still has to set


# ---------- checking ----------

def read(file):
    """The file's text (UTF-8; a byte-order mark from Windows editors is dropped)."""
    return Path(file).read_text(encoding='utf-8-sig')


def problem(file):
    """None when the file is readable YAML with named settings, else one plain sentence saying what to fix and where."""
    p = Path(file)
    try:
        text = read(p)
        data = yaml.safe_load(text)
    except UnicodeDecodeError:
        return f'{p.name} is not saved as UTF-8 text. Open it in a text editor and save it again with the encoding UTF-8.'
    except yaml.YAMLError as ex:
        mark = getattr(ex, 'problem_mark', None) or getattr(ex, 'context_mark', None)
        lines = text.split('\n')
        n = min(mark.line, len(lines) - 1) if mark else None
        line = lines[n].strip() if n is not None else ''
        why = getattr(ex, 'problem', None) or 'it cannot be read'
        if '\\t' in why or (n is not None and '\t' in lines[n][:len(lines[n]) - len(lines[n].lstrip())]):
            why = 'the line starts with a tab; use spaces instead'
        elif 'mapping values are not allowed' in why:
            why = 'text that contains a colon must be inside "double quotes"'
        elif 'end of stream' in why or 'end of the stream' in why:
            why = 'a quote or bracket is opened but never closed'
        elif 'block end' in why or "',' or" in why:
            why = 'check the spaces at the start, and that every quote and bracket is closed, on this line and the one above'
        where = f' on line {n + 1}' + (f' ("{line[:60]}")' if line else '') if n is not None else ''
        return f'{p.name} has a formatting mistake{where}: {why}.'
    if not isinstance(data, dict):
        return f'{p.name} is empty.' if data is None else f'{p.name} should contain "name: value" lines, but it does not.'
    return None


def marked(text):
    """Dotted keys whose line still carries a "# CHANGE" marker (example values the user has not set)."""
    lines = text.split('\n')
    return ['.'.join(path) for i, _, path in _index(lines) if CHANGE.search(split_comment(KEY.match(lines[i])[3])[1])]


def unmark(text, dotted):
    """Drop the "# CHANGE" marker on the line of a key that now has the user's value (a note after "CHANGE:" stays)."""
    lines = text.split('\n')
    for i, _, path in _index(lines):
        key = '.'.join(path)
        if key != dotted and not dotted.startswith(key + '.'):
            continue
        val, comment = split_comment(KEY.match(lines[i])[3])
        m = CHANGE.search(comment)
        if m:
            head = lines[i][:len(lines[i]) - len(comment)]
            note = m[1].strip() if re.match(r'#\s*CHANGE:', comment.strip()) else ''   # "(~42,000 a year)" belonged to the example
            lines[i] = head + (f'   # {note}' if note else '')
    return '\n'.join(lines)


# ---------- formatting ----------

def scalar(v):
    """A YAML scalar that parses back to exactly v (plain when safe, else double-quoted JSON)."""
    if v is None:
        return 'null'
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, (int, float)):
        return repr(v) if isinstance(v, float) else str(v)
    s = str(v)
    if PLAIN.match(s) and not s.endswith(' ') and ' #' not in s:
        try:
            if yaml.safe_load(s) == s:
                return s
        except yaml.YAMLError:
            pass
    return json.dumps(s, ensure_ascii=False)


def flow(v):
    """Inline (flow) form: [a, b] / {k: v}; nested values inline too."""
    if isinstance(v, dict):
        return '{' + ', '.join(f'{scalar(k)}: {flow(x)}' for k, x in v.items()) + '}'
    if isinstance(v, (list, tuple)):
        return '[' + ', '.join(flow(x) for x in v) + ']'
    return scalar(v)


def block(v, indent, comments=None):
    """Block lines for a list or mapping value, children at `indent` spaces."""
    pad = ' ' * indent
    out = []
    if isinstance(v, dict):
        for k, x in v.items():
            if isinstance(x, dict) and x:
                out.append(f'{pad}{scalar(k)}:')
                out += block(x, indent + 2)
            else:
                out.append(f'{pad}{scalar(k)}: {flow(x)}')
        return out
    for x in v:
        if isinstance(x, dict) and x:
            first = True
            for k, y in x.items():
                lead = f'{pad}- ' if first else f'{pad}  '
                out.append(f'{lead}{scalar(k)}: {flow(y)}')
                first = False
        else:
            line = f'{pad}- {flow(x)}'
            c = (comments or {}).get(_ckey(x))
            out.append(line + c if c else line)
    return out


def _ckey(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False)


def split_comment(text):
    """('value part', ' # comment' or '') for the text after `key:` or `-`, ignoring # inside quotes."""
    q = None
    for i, ch in enumerate(text):
        if q:
            if ch == q and (q == "'" or text[i - 1] != '\\'):
                q = None
        elif ch in '"\'' and (i == 0 or text[i - 1] in ' [{,:'):
            q = ch
        elif ch == '#' and (i == 0 or text[i - 1] in ' \t'):
            j = i
            while j > 0 and text[j - 1] in ' \t':
                j -= 1
            return text[:j], text[j:]
    return text.rstrip(), text[len(text.rstrip()):] if text.strip() else ''


# ---------- locating keys ----------

def _unq(k):
    return k[1:-1] if k[:1] in '"\'' else k


def _index(lines):
    """[(line_no, indent, path tuple)] for every mapping key line; list items add an opaque '[]' level."""
    out, stack, skip_deeper = [], [], None
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        ind = len(line) - len(line.lstrip(' '))
        if skip_deeper is not None:
            if ind > skip_deeper:
                continue
            skip_deeper = None
        m = ITEM.match(line)
        if m:
            stack = [e for e in stack if e[0] < ind] + [(ind, '[]')]
            continue
        m = KEY.match(line)
        if not m:
            continue
        stack = [e for e in stack if e[0] < ind] + [(ind, _unq(m[2]))]
        out.append((i, ind, tuple(k for _, k in stack)))
        if re.match(r'^\s*[|>][0-9+-]*\s*(#.*)?$', m[3]):
            skip_deeper = ind
    return out


def _block_end(lines, i, ind):
    """Index after the last content line that belongs to the key on line i (indent ind)."""
    end, j = i + 1, i + 1
    while j < len(lines):
        line = lines[j]
        s = line.strip()
        if s and not s.startswith('#'):
            li = len(line) - len(line.lstrip(' '))
            if li < ind or (li == ind and not ITEM.match(line)):
                break
            end = j + 1
        j += 1
    return end


def _get(data, parts):
    for p in parts:
        data = data[int(p)] if isinstance(data, list) else data[p]
    return data


def _set(data, parts, value, create):
    cur = data
    for p in parts[:-1]:
        if isinstance(cur, list):
            cur = cur[int(p)]
        else:
            if p not in cur or cur[p] is None:
                if not create:
                    raise KeyError(f'section {".".join(parts[:-1])} not found')
                cur[p] = {}
            cur = cur[p]
    last = parts[-1]
    if isinstance(cur, list):
        cur[int(last)] = value
    else:
        cur[last] = value


def _render_value(lines, i, ind, value):
    """Replacement lines for the key on line i: same style as before (inline stays inline, block stays block)."""
    m = KEY.match(lines[i])
    val, comment = split_comment(m[3])
    end = _block_end(lines, i, ind)
    is_inline = bool(val.strip())
    head = f'{m[1]}{m[2]}:'
    if not isinstance(value, (list, dict)) or not value:
        return [f'{head} {flow(value)}{comment}'], end
    if is_inline and not re.match(r'^\s*[|>]', val):
        return [f'{head} {flow(value)}{comment}'], end
    # block: keep the existing child indentation; entries whose value is unchanged keep their lines (and comments)
    child = None
    starts = []
    for j in range(i + 1, end):
        line = lines[j]
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        li = len(line) - len(line.lstrip(' '))
        if child is None:
            child = li
        if li == child and (ITEM.match(line) if isinstance(value, list) else KEY.match(line)):
            starts.append(j)
    if child is None:
        child = ind + 2
    pool = []   # [(parsed entry, its lines)]
    for n, s in enumerate(starts):
        e = starts[n + 1] if n + 1 < len(starts) else end
        chunk = lines[s:e]
        while chunk and not chunk[-1].strip():
            chunk = chunk[:-1]
        try:
            parsed = yaml.safe_load('\n'.join(x[child:] if x[:child].strip() == '' else x for x in chunk))
        except yaml.YAMLError:
            continue
        if isinstance(value, list) and isinstance(parsed, list) and len(parsed) == 1:
            pool.append((_ckey(parsed[0]), chunk))
        elif isinstance(value, dict) and isinstance(parsed, dict) and len(parsed) == 1:
            pool.append((_ckey(parsed), chunk))
    out = [f'{head}{comment}']
    entries = value if isinstance(value, list) else [{k: v} for k, v in value.items()]
    for x in entries:
        hit = next((n for n, (k, _) in enumerate(pool) if k == _ckey(x)), None)
        if hit is not None:
            out += pool.pop(hit)[1]
        else:
            out += block([x] if isinstance(value, list) else x, child)
    starts_first = starts[0] if starts else end
    return out[:1] + lines[i + 1:starts_first] + out[1:], end


def set_path(file, dotted, value, create=True):
    """Set a dotted key (`a.b.0.c`) in a YAML file, keeping comments and layout. Returns the new parsed data."""
    p = Path(file)
    bad = problem(p)
    if bad and 'is empty' not in bad:
        raise ValueError(bad)
    text = read(p)
    data = yaml.safe_load(text) or {}
    parts = [x for x in str(dotted).split('.') if x != '']
    if not parts:
        raise ValueError('empty key')
    want = copy.deepcopy(data)
    _set(want, parts, copy.deepcopy(value), create)
    lines = text.split('\n')
    trailing_nl = text.endswith('\n')
    if trailing_nl:
        lines = lines[:-1]
    idx = _index(lines)
    found = {path: (i, ind) for i, ind, path in reversed(idx)}   # first occurrence wins

    # Deepest existing block-mapping key on the path, but never below a list (lists are rewritten whole).
    k = 0
    for n in range(1, len(parts) + 1):
        if tuple(parts[:n]) not in found:
            break
        k = n
        node = _get(data, parts[:n])
        if n < len(parts) and isinstance(node, list):
            break
    if k:
        i, ind = found[tuple(parts[:k])]
        m = KEY.match(lines[i])
        inline = bool(split_comment(m[3])[0].strip())
        if k == len(parts) or isinstance(_get(data, parts[:k]), list) or inline:
            new, end = _render_value(lines, i, ind, _get(want, parts[:k]))
            lines[i:end] = new
            return _write(p, lines, trailing_nl, want, text)
    # Missing key: add it (and its missing parents) at the end of the deepest existing parent mapping.
    if k:
        i, ind = found[tuple(parts[:k])]
        end = _block_end(lines, i, ind)
        child = ind + 2
        for j in range(i + 1, end):
            s = lines[j].strip()
            if s and not s.startswith('#'):
                child = len(lines[j]) - len(lines[j].lstrip(' '))
                break
    else:
        end = len(lines)
        while end > 0 and not lines[end - 1].strip():
            end -= 1
        child = 0
    if not create and len(parts) - k > 1:
        raise KeyError(f'section {".".join(parts[:-1])} not found')
    rest = parts[k:]
    sub = _get(want, parts[:k + 1])
    pad = ' ' * child
    if isinstance(sub, dict) and sub:
        new = [f'{pad}{scalar(rest[0])}:'] + block(sub, child + 2)
    elif isinstance(sub, list) and sub and any(isinstance(x, dict) for x in sub):
        new = [f'{pad}{scalar(rest[0])}:'] + block(sub, child + 2)
    else:
        new = [f'{pad}{scalar(rest[0])}: {flow(sub)}']
    lines[end:end] = new
    return _write(p, lines, trailing_nl, want, text)


def _write(p, lines, trailing_nl, want, original):
    out = '\n'.join(lines) + ('\n' if trailing_nl else '')
    try:
        got = yaml.safe_load(out)
    except yaml.YAMLError as ex:
        raise ValueError(f'this change would damage {p.name}, so nothing was saved; edit the file by hand ({ex})') from None
    if got != want:
        raise ValueError(f'{p.name} is laid out in a way this editor cannot change safely, so nothing was saved; edit it by hand')
    if out != original:
        p.write_text(out, encoding='utf-8')
    return got
