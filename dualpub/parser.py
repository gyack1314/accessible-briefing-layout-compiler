""".read 行导向源语言解析器。

语法（每行一个声明，section/compare 用花括号成组）：

    doc <名称>
    import <文档名> as <别名>
    unit <单位名> = <单位符号>
    object <名称> <种类> [only <媒介>] [units <单位名>]
           [cell_width <整数>] [row_height <整数>] [ref <限定名> ...]
    section <名称> { say "..." | ref <限定名> [alt <限定名> for <媒介>] }
    compare <名称> { column "标签" ref <限定名> | keep_pair }
    legend <对象> <对象> [keep_page]
    order <块> before <块> [before ...]

解析器只做语法工作；跨文档解析、可见性与替代全部交给 resolver。
"""
from __future__ import annotations

from pathlib import Path

from .diagnostics import Code, Diagnostics
from .model import Block, Document, Legend, ObjectDecl, Ref

_KEYWORDS = {"doc", "import", "as", "unit", "object", "only", "units",
             "cell_width", "row_height", "ref", "section", "say", "alt",
             "for", "compare", "column", "keep_pair", "legend",
             "keep_page", "order", "before"}


def tokenize(line: str) -> list[str]:
    """按空白切词，保留双引号字符串整体。"""
    tokens: list[str] = []
    buf = ""
    quoted = False
    for ch in line.strip():
        if ch == '"':
            quoted = not quoted
            buf += ch
        elif ch.isspace() and not quoted:
            if buf:
                tokens.append(buf)
                buf = ""
        else:
            buf += ch
    if buf:
        tokens.append(buf)
    return tokens


def _unquote(token: str) -> str:
    if len(token) >= 2 and token[0] == '"' and token[-1] == '"':
        return token[1:-1]
    return token


def _parse_block_line(block, tokens: list[str], line_no: int,
                      diags: Diagnostics) -> None:
    head = tokens[0]
    if head == "say":
        block.says.append((_unquote(tokens[1]), line_no))
    elif head == "ref":
        ref = _parse_ref(tokens, line_no, diags)
        if ref:
            block.refs.append(ref)
    elif head == "column":
        label = _unquote(tokens[1])
        ref = _parse_ref(tokens, line_no, diags)
        if ref:
            block.columns.append((label, ref))
    elif head == "keep_pair":
        block.keep_pair = True
    else:
        diags.add(Code.UNRESOLVED, f"块内无法识别的声明：{head}",
                  where=f":{line_no}")


def _parse_ref(tokens: list[str], line_no: int, diags: Diagnostics) -> Ref | None:
    """ref <限定名> [alt <限定名> for <媒介>]"""
    try:
        i = tokens.index("ref")
    except ValueError:
        return None
    try:
        target = tokens[i + 1]
    except IndexError:
        diags.add(Code.UNRESOLVED, "ref 缺少目标名", where=f":{line_no}")
        return None
    ref = Ref(target=target, line=line_no)
    rest = tokens[i + 2:]
    if rest and rest[0] == "alt":
        try:
            ref.alt = rest[1]
            if rest[2] == "for":
                ref.alt_media = rest[3]
            else:
                diags.add(Code.UNRESOLVED, "alt 子句缺少 for <媒介>",
                          where=f":{line_no}")
        except IndexError:
            diags.add(Code.UNRESOLVED, "alt 子句不完整", where=f":{line_no}")
    return ref


def parse_document(path: str | Path, diags: Diagnostics) -> Document | None:
    path = Path(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    doc: Document | None = None
    open_block: Block | None = None

    for line_no, raw in enumerate(lines, 1):
        stripped = raw.split("//", 1)[0].strip()
        if not stripped:
            continue
        where = f"{path.name}:{line_no}"
        tokens = tokenize(stripped)
        head = tokens[0]

        if open_block is not None:
            if head == "}":
                open_block = None
                continue
            _parse_block_line(open_block, tokens, line_no, diags)
            continue

        if head == "doc":
            doc = Document(name=tokens[1], path=str(path))
        elif head == "import":
            # import <文档名> as <别名>
            doc.imports[tokens[3]] = tokens[1]
        elif head == "unit":
            # unit <名称> = <符号>
            name, symbol = tokens[1], tokens[3]
            doc.units[name] = symbol
        elif head == "object":
            decl = _parse_object(tokens, line_no, doc, diags)
            doc.object_list.append(decl)
        elif head in ("section", "compare"):
            block = Block(name=tokens[1], kind=head, line=line_no)
            doc.blocks.append(block)
            if "{" in stripped and "}" in stripped:
                # 单行块：section s { ... }
                inner = stripped[stripped.index("{") + 1:stripped.rindex("}")]
                for sub in inner.split(";"):
                    sub = sub.strip()
                    if sub:
                        _parse_block_line(block, tokenize(sub), line_no, diags)
            elif stripped.endswith("{"):
                open_block = block
        elif head == "legend":
            legend = Legend(a=tokens[1], b=tokens[2], line=line_no,
                            keep_page="keep_page" in tokens)
            doc.legends.append(legend)
        elif head == "order":
            doc.order = [t for t in tokens[1:] if t != "before"]
        else:
            diags.add(Code.UNRESOLVED, f"无法识别的声明：{head}", where=where)

    if open_block is not None:
        diags.add(Code.UNRESOLVED, f"块 {open_block.name} 缺少闭合花括号",
                  where=f"{path.name}:{open_block.line}")
    if doc is None:
        diags.add(Code.UNRESOLVED, f"{path.name} 缺少 doc 声明", where=path.name)
    return doc


def _parse_object(tokens: list[str], line_no: int, doc: Document,
                  diags: Diagnostics) -> ObjectDecl:
    name, kind = tokens[1], tokens[2]
    decl = ObjectDecl(name=name, kind=kind, line=line_no, doc=doc.name)
    i = 3
    while i < len(tokens):
        t = tokens[i]
        if t == "only":
            decl.only = tokens[i + 1]
            i += 2
        elif t == "units":
            decl.unit = tokens[i + 1]
            i += 2
        elif t == "cell_width":
            decl.cell_width = int(tokens[i + 1])
            i += 2
        elif t == "row_height":
            decl.row_height = int(tokens[i + 1])
            i += 2
        elif t == "ref":
            decl.refs.append(Ref(target=tokens[i + 1], line=line_no))
            i += 2
        else:
            diags.add(Code.UNRESOLVED, f"object 修饰无法识别：{t}",
                      where=f"{doc.name}:{line_no}", identity=name)
            i += 1
    return decl


def load_documents(paths: list[str | Path], diags: Diagnostics) -> dict[str, Document]:
    docs: dict[str, Document] = {}
    for path in paths:
        doc = parse_document(path, diags)
        if doc is None:
            continue
        if doc.name in docs:
            diags.add(Code.DUPNAME, f"文档名 {doc.name} 被重复定义",
                      where=path, identity=doc.name)
        docs[doc.name] = doc
    return docs
