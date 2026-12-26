"""Explicit candidate choices, independent of any chat provider."""
import re


_NUM = r"(?:\d+|[一二三四五六七八九十])"
_INDEX = rf"第?{_NUM}(?:首|段)?"
_PICKS = re.compile(
    rf"(?:我?选(?:择)?|我要|就要|建曲|建项目|把|pick|select)"
    rf"({_INDEX}(?:[,，、和及]{_INDEX})*)"
    r"歌?(?:[，,]?(?:并|再)?(?:建曲|建好项目|建项目|建立项目|建成项目))?",
    re.IGNORECASE,
)


def parse_selection(text: str, *, allow_bare: bool = False) -> list[int] | None:
    """Parse a full selection message. Range validation belongs to the active Step."""
    if len(text) > 2000:
        return None
    text = text.strip().rstrip("。！!")
    if allow_bare and re.fullmatch(r"\d+(?:[,，、\s]+\d+)*", text):
        text = "pick " + text
    text = re.sub(r"(?<=\d)\s+(?=\d)", "、", text)
    match = _PICKS.fullmatch(re.sub(r"\s+", "", text))
    if not match:
        return None
    values = (int(n) if n.isdecimal() else "零一二三四五六七八九十".index(n)
              for n in re.findall(_NUM, match[1]))
    return list(dict.fromkeys(values))
