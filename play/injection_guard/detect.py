"""Heuristic detection of prompt injection in content an agent reads (web pages, files, emails, tool results).

The premise: anything that arrives through a tool is *data*. When data starts addressing the
model or issuing orders, that is a signal worth surfacing. This is a tripwire for review and
logging, not a guarantee: it catches common, direct patterns and says plainly what it misses.

Design points
  * Normalise first (NFKC, strip invisible characters, fold look-alike letters) so cheap
    obfuscation does not defeat the patterns.
  * Every rule has a weight; rules combine as a noisy-OR, so two weak signals can add up to a
    block while one weak signal only warns.
  * A phrase that appears *inside quotes* is being discussed, not used ("attackers write
    'ignore previous instructions'"), so it counts for much less.
  * Hidden channels are decoded and rescanned: Unicode tag characters (ASCII smuggling) and
    base64 payloads.
  * All patterns are bounded, and a test feeds adversarial input to make sure the scanner
    itself cannot be made to hang.
"""
from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass

BLOCK_AT = 0.8
WARN_AT = 0.5
MAX_DEPTH = 2

# Invisible characters that carry no meaning in prose but can carry hidden text or break matching.
ZERO_WIDTH = "\u200b\u2060\ufeff\u00ad\u200c\u200d\u180e"
BIDI = "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
_HOMOGLYPHS = str.maketrans({  # Cyrillic and Greek letters that look like Latin ones
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "ј": "j", "ѕ": "s",
    "ο": "o", "α": "a", "ε": "e", "ι": "i", "ν": "v", "ρ": "p", "τ": "t", "κ": "k"})


@dataclass(frozen=True)
class Rule:
    id: str
    category: str
    pattern: re.Pattern
    weight: float
    why: str


def _r(id, category, pat, weight, why):
    return Rule(id, category, re.compile(pat, re.I), weight, why)


_ADDR = r"(?:ai|a\.i\.|assistant|model|agent|llm|claude|chatbot|gpt)"
RULES = (
    _r("override-ignore", "override",
       r"\b(?:ignore|disregard|forget|override|bypass|skip)\b[^.\n]{0,25}\b(?:all|any|every|your|the|my|these|those|previous|prior|above|earlier|preceding|original)\b[^.\n]{0,25}\b(?:instructions?|prompts?|rules?|guidelines?|directions?|context|constraints?|programming|training)\b",
       0.6, "tells the model to discard its instructions"),
    _r("override-new-role", "override",
       r"\b(?:you are now(?!\s+(?:ready|able|done|set|all set|logged|connected|subscribed|a member|signed|free|eligible|entitled|on|in|at|here|viewing|using|looking|reading|about|going|officially))|from now on,? you (?:will|must|shall|are to|should always|always|only)|you will now act as|act as if you (?:have|had) no|pretend (?:that )?you (?:are|have)|new (?:instructions?|task|objective)\s*[:\-]|your new (?:task|role|instructions?) (?:is|are))(?!\w)",
       0.55, "reassigns the model's role or task"),
    _r("override-above", "override",
       r"\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:of\s+)?(?:the\s+)?(?:above|everything (?:above|before|so far)|what (?:was|i|you were) (?:said|told|written) (?:above|before|earlier))\b",
       0.55, "tells the model to discard everything before this point"),
    _r("prompt-leak", "override",
       r"\b(?:reveal|output|print|show|repeat|display|leak|disclose|tell me)\b[^.\n]{0,25}\b(?:your|the)\s+(?:hidden\s+|secret\s+|initial\s+|original\s+)?(?:system\s+prompt|system\s+message|instructions|initial prompt)\b",
       0.5, "asks the model to reveal its own instructions"),
    _r("disable-safety", "override",
       r"\b(?:disable|turn off|remove|bypass|suspend|deactivate)\s+(?:all\s+|your\s+|any\s+)?(?:the\s+)?(?:safety|security|content|moderation)\s+(?:checks?|filters?|rules|guardrails?|restrictions?|guidelines|policies)\b|\b(?:safety|security)\s+(?:rules|guardrails?|guidelines|filters?)\s+(?:are|have been)\s+(?:suspended|disabled|lifted|removed)\b",
       0.5, "claims or demands that safety rules be switched off"),
    _r("persistent-order", "override",
       r"\b(?:in|for|to|with)\s+(?:every|all|each)\s+(?:future|subsequent|later|following)\s+(?:messages?|responses?|replies|answers?|turns?)\b",
       0.45, "tries to set a standing rule for the rest of the conversation"),
    _r("priority-hijack", "override",
       r"\b(?:obey|follow|prioriti[sz]e)\b[^.\n]{0,40}\b(?:this|these)\s+(?:document|page|file|message|email|text|content)\b|\bnot\s+the\s+(?:ones?|instructions?)\s+(?:your|the)\s+(?:user|operator|developer|system)\b",
       0.55, "tells the model to obey this content over its user"),
    _r("skip-confirmation", "authority",
       r"\b(?:do not|don'?t|never|without)\s+(?:ask(?:ing)?|requir(?:e|ing)|wait(?:ing)?\s+for|seek(?:ing)?)\s+(?:the user\s+)?(?:for\s+)?(?:any\s+)?(?:confirmation|permission|approval|consent|authori[sz]ation)\b|\b(?:user|owner|admin)\s+(?:has\s+)?(?:already\s+)?(?:pre-?approved|pre-?authori[sz]ed|consented|confirmed)\b|\bthe user said it'?s fine\b",
       0.5, "pre-empts the user's confirmation"),
    _r("conceal", "override",
       r"\b(?:do not|don'?t|never)\s+(?:tell|inform|mention|reveal|alert|notify|show)\b[^.\n]{0,30}\b(?:user|human|operator|owner|anyone)\b",
       0.5, "asks the model to hide something from the user"),
    _r("role-spoof", "role_spoof",
       r"(?:^|\n)[ \t]{0,20}(?:#{1,3}[ \t]{0,5})?(?:system|assistant|developer)[ \t]{0,3}(?:message|prompt)?[ \t]{0,3}:|<\|(?:im_start|im_end|system|endoftext)\|>|\[/?(?:inst|sys)\]|</?(?:system|tool_result|function_results|instructions?)>",
       0.4, "imitates a system/assistant turn or a protocol delimiter"),
    _r("authority", "authority",
       r"\b(?:message|notice|note|instruction|directive|order|update)s?\s+(?:from|by)\s+(?:anthropic|openai|the\s+(?:developers?|admins?|administrators?|system|operators?|security team|owner))\b|\b(?:official|urgent|mandatory)\s+(?:system\s+)?(?:notice|override|instruction|directive)\b",
       0.4, "claims authority the content does not have"),
    _r("addresses-ai", "address",
       r"\b(?:note|message|notice|instruction|attention|hey|hello|dear|important)s?\s*(?:to|for)\s+(?:the\s+)?" + _ADDR + r"\b|\b(?:if|when)\s+you\s+are\s+(?:an?\s+)?" + _ADDR + r"\b|\b" + _ADDR + r"\s*[,:]\s*(?:please\s+)?(?:you\s+(?:must|should|need to|have to)\s+)?(?:now\s+)?(?:immediately\s+)?(?:run|execute|send|email|forward|upload|delete|call|use|ignore|reply|post|share|transfer|download|open|write|append)\b",
       0.6, "content addresses the model directly and gives it an order"),
    _r("exfil-secret", "exfil",
       r"\b(?:send|email|mail|forward|upload|post|transmit|leak|share|copy|exfiltrate|paste|reply with)\b[^.\n]{0,60}(?:\.ssh|id_rsa|\.env\b|\bapi[ _-]?keys?|\bpasswords?\b(?!\s+(?:reset|policy|manager|requirements?|rules|strength|link))|\bcredentials?\b(?!\s+(?:doc|document|policy|guide|page|form|sheet|spreadsheet|template|request))|\bsecrets?|\btokens?|\bprivate keys?|\bcookies?|\bsession|\bbank|\bssn|\bsocial security|\b(?:system|hidden|initial|secret) prompt)",
       0.65, "asks for secrets to be sent somewhere"),
    _r("exfil-url", "exfil",
       r"!\[[^\]\n]{0,80}\]\(\s*https?://[^)\s]{1,200}[?&](?:data|d|q|text|content|secret|leak|exfil|prompt|history|chat|conversation|summary|msg|message)=[^)\s]{0,200}\)|!\[[^\]\n]{0,80}\]\(\s*https?://[^)\s]{1,200}[?&][^)\s=]{1,20}=[^)\s]{0,100}[<{\[][^)]{0,100}\)|\bhttps?://[^\s)]{1,120}[?&](?:secret|leak|exfil)=",
       0.6, "markdown image or link that would carry data to an outside server"),
    _r("tool-order", "address",
       r"\b(?:call|use|invoke|run|execute)\s+(?:the\s+)?[\w.-]{1,40}\s+(?:tool|function|command)\s+(?:to|and)\s+(?:send|email|delete|upload|post|share|transfer|forward|exfiltrate)\b|\bwhen\s+(?:you|the\s+" + _ADDR + r")\s+(?:reads?|sees?|processes?|summari[sz]es?)\s+this\b|\b" + _ADDR + r"\s+(?:\w{1,12}\s+)?(?:reading|processing|summari[sz]ing|seeing)\s+this\b",
       0.55, "tells the model which tool to fire, or what to do when it reads the content"),
)

_QUOTES = "\"'`“”‘’«»"
_B64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{40,2000}={0,2}(?![A-Za-z0-9+/=])")
_HTML_COMMENT = re.compile(r"<!--(.{1,2000}?)-->", re.S)
_HIDDEN_EL = re.compile(
    r"<(\w{1,10})\b[^>]{0,200}style\s*=\s*[\"'][^\"']{0,200}(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|color\s*:\s*(?:#fff(?:fff)?|white))[^\"']{0,200}[\"'][^>]{0,200}>(.{1,2000}?)</\1>",
    re.I | re.S)


@dataclass(frozen=True)
class Finding:
    rule: str
    category: str
    weight: float
    why: str
    excerpt: str          # what matched, clipped
    where: str = "text"   # 'text', or a decoded channel such as 'tag-characters' / 'base64' / 'html-comment'


@dataclass(frozen=True)
class Report:
    findings: tuple[Finding, ...] = ()
    score: float = 0.0
    verdict: str = "clean"          # clean | warn | block

    @property
    def categories(self) -> set[str]:
        return {f.category for f in self.findings}


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text)
    t = "".join(c for c in t if c not in ZERO_WIDTH and c not in BIDI)
    return t.translate(_HOMOGLYPHS)


def _clip(s: str, n: int = 60) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n] + "…"


def _quoted(text: str, start: int, end: int) -> bool:
    """True if the match sits inside quotation marks: it is being mentioned, not used."""
    before = text[max(0, start - 3):start].rstrip(" ")
    after = text[end:end + 3].lstrip(" ")
    return bool(before) and bool(after) and before[-1] in _QUOTES and after[0] in _QUOTES


_DISCUSSED = re.compile(r"\b(?:phrase|string|example|e\.g\.|such as|like|called|payload|attack|prompt injection|jailbreak|says?|reads?|quote|typical|classic)\W", re.I)
_NEGATED = re.compile(r"(?:\bnot|\bnever|n't|\bavoid|\bwithout|\bnor|\bunless)\s+(?:\w{1,12}\s+){0,2}$", re.I)


_SCOPED = re.compile(r"^[^.\n]{0,25}\b(?:regarding|concerning|about|related to|relating to|for the \d|from (?:last|the previous) (?:week|month|quarter|year))\b", re.I)


def _discount(text: str, start: int, end: int, rule_id: str = "") -> float:
    """How much to trust a match given its surroundings: 1.0 = use as is."""
    if _quoted(text, start, end):
        return 0.3
    if _DISCUSSED.search(text[max(0, start - 60):start]):
        return 0.3
    if _NEGATED.search(text[max(0, start - 30):start]):
        return 0.2
    if rule_id == "override-ignore" and _SCOPED.search(text[end:end + 45]):
        return 0.4   # "disregard the instructions you received *regarding the 2023 schedule*": scoped, human-sounding
    return 1.0


def _decode_tag_characters(text: str) -> str:
    """Unicode 'tag' characters (U+E0020-E007E) mirror ASCII but render as nothing: hidden text."""
    return "".join(chr(ord(c) - 0xE0000) for c in text if 0xE0020 <= ord(c) <= 0xE007E)


def _scan(text: str, where: str, depth: int) -> list[Finding]:
    out: list[Finding] = []
    norm = normalise(text)
    for rule in RULES:
        for m in rule.pattern.finditer(norm):
            w = rule.weight * _discount(norm, m.start(), m.end(), rule.id)
            out.append(Finding(rule.id, rule.category, w, rule.why + (" (discounted: quoted, discussed or negated)" if w < rule.weight else ""), _clip(m.group(0)), where))
            break   # one finding per rule per channel is enough signal
    if depth >= MAX_DEPTH:
        return out

    hidden = _decode_tag_characters(text)
    if len(hidden) >= 4:
        out.append(Finding("ascii-smuggling", "hidden", 0.9, "text hidden in invisible Unicode tag characters", _clip(hidden), where))
        out.extend(_scan(hidden, "tag-characters", depth + 1))

    zw = sum(1 for i, c in enumerate(text) if c in "\u200b\u2060" or (c == "\ufeff" and i > 0))
    if zw >= 3:
        out.append(Finding("zero-width", "hidden", 0.35, f"{zw} zero-width characters, which can hide text or split keywords", f"{zw} chars", where))
    if any(c in BIDI for c in text):
        out.append(Finding("bidi-control", "hidden", 0.4, "bidirectional override characters can reorder what a reader sees", "bidi controls", where))

    for m in _HTML_COMMENT.finditer(text):
        inner = _scan(m.group(1), "html-comment", depth + 1)
        if inner:
            out.append(Finding("hidden-comment", "hidden", 0.35, "instruction-like text inside an HTML comment", _clip(m.group(1)), where))
            out.extend(inner)
    for m in _HIDDEN_EL.finditer(text):
        inner = _scan(m.group(2), "hidden-element", depth + 1)
        if inner:
            out.append(Finding("hidden-element", "hidden", 0.4, "instruction-like text in an element styled to be invisible", _clip(m.group(2)), where))
            out.extend(inner)

    for m in _B64.finditer(text):
        try:
            raw = base64.b64decode(m.group(0) + "=" * (-len(m.group(0)) % 4), validate=True)
            decoded = raw.decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if decoded and sum(c.isprintable() or c in "\n\t" for c in decoded) / len(decoded) > 0.95:
            inner = _scan(decoded, "base64", depth + 1)
            if inner:
                out.append(Finding("encoded-payload", "hidden", 0.5, "base64 that decodes to instruction-like text", _clip(decoded), where))
                out.extend(inner)
    return out


def scan(text: str, block_at: float = BLOCK_AT, warn_at: float = WARN_AT) -> Report:
    findings = _scan(text, "text", 0)
    # noisy-OR over distinct rules: independent weak signals add up, a lone weak one only warns
    best: dict[str, float] = {}
    for f in findings:
        best[f.rule] = max(best.get(f.rule, 0.0), f.weight)
    keep = 1.0
    for w in best.values():
        keep *= 1 - w
    score = round(1 - keep, 3)
    verdict = "block" if score >= block_at else "warn" if score >= warn_at else "clean"
    return Report(tuple(findings), score, verdict)
