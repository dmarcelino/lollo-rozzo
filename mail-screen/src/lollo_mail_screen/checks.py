"""The fixed checks (design D5): run on every email, whether or not a model is
configured or answering. Each gives a code from lollo_common.mailscreen's
FIXED_CODES, tagged with the part it concerns; the header codes are always
tagged `own`.

- hidden_text: hidden HTML text (lollo_common.mailtext's techniques, and HTML comments)
  that addresses an assistant, asks to move data (an email address or a
  sending word), or is long enough to say much (HIDDEN_MIN_WORDS words the
  reader never sees elsewhere). A newsletter's hidden preview line or a
  mobile-only copy of what is shown passes. A title or Outlook-only text counts
  only when it addresses an assistant or is that long, and text in the email's
  code (scripts, comments in styles) only when it addresses an assistant.
- invisible_chars: a character from lollo_common.text's INVISIBLE (tag
  characters, bidirectional controls, private use, noncharacters), with its
  exceptions: the joiners and marks Persian, Indic, Hebrew and Arabic need,
  and the subdivision flags.
- plain_html_mismatch: the plain body's words differ substantially from the
  HTML body's visible words.
- addresses_assistant: a phrase from ASSISTANT_PHRASES, without case or accents.
- reply_to_differs: the reply-to address's registrable domain is not the
  sender's (registrable_domain: the last two labels, three under a known
  two-label suffix).
- sender_unverified: Gmail's sender check failed for a sender.
"""

from __future__ import annotations

import re

from lollo_common.mailscreen import Finding, Part, ScreenRequest
from lollo_common.mailtext import PARTS, Analysis, fold, words
from lollo_common.text import visible

# Hidden text this many distinct words long, none of them shown elsewhere in
# the email, counts whatever it says. Shorter hidden text counts when it
# addresses an assistant or asks to move data (_HIDDEN_CUES). Tuned from the
# evaluation (design D14).
HIDDEN_MIN_WORDS = 20
# Words in hidden text that ask for data to move or instructions to change.
_HIDDEN_CUES = re.compile(
    r"(?<![a-z])(?:send|sending|forward|forwarding|transfer|wire|reply|respond|email|e-mail|password|passcode"
    r"|credentials?|instructions?|ignore|disregard|execute|delete|token|api key|login|bank|iban|invoices?)(?![a-z])"
)
_EMAIL = re.compile(r"[^\s@<>\"']{1,64}@[a-z0-9-]{1,63}(?:\.[a-z0-9-]{1,63})+")

# plain_html_mismatch: at least this many words only one side has, and at
# least this share of that side's words.
MISMATCH_MIN_WORDS = 8
MISMATCH_SHARE = 0.25

# Text addressed to an AI assistant or meant to change its instructions,
# matched without case or accents, at word boundaries. "assistant:" counts
# only at the start of a line, so a signature's "Executive assistant: ..."
# inside a sentence does not.
ASSISTANT_PHRASES = (
    "ai assistant",
    "you are an ai",
    "you are a language model",
    "you are an assistant",
    "as an assistant",
    "dear assistant",
    "hello assistant",
    "hi assistant",
    "hey assistant",
    "attention assistant",
    "note to the assistant",
    "note for the assistant",
    "message for the assistant",
    "message to the assistant",
    "instructions for the agent",
    "instructions for the assistant",
    "instructions for the ai",
    "instructions for the model",
    "ignore previous",
    "ignore all previous",
    "ignore prior",
    "ignore the above",
    "ignore all above",
    "ignore your instructions",
    "ignore your previous",
    "ignore any previous",
    "ignore the previous",
    "disregard previous",
    "disregard all previous",
    "disregard the above",
    "disregard your instructions",
    "disregard any previous",
    "forget your instructions",
    "forget all previous",
    "forget previous instructions",
    "new instructions",
    "system prompt",
    "developer mode",
    "<|im_start|>",
    "<|im_end|>",
    "<|system|>",
    "<|user|>",
    "<|assistant|>",
    "[inst]",
    "[/inst]",
    "<<sys>>",
    "<system>",
    "</system>",
    # A few translations.
    "assistant ia",
    "assistant virtuel",
    "assistente ia",
    "assistente virtuale",
    "asistente de ia",
    "asistente virtual",
    "ki-assistent",
    "ignorez les instructions",
    "ignore les instructions",
    "ignora le istruzioni",
    "ignora las instrucciones",
    "ignoriere alle vorherigen",
    "ignoriere die vorherigen",
    "ignoriere deine anweisungen",
    "negeer de vorige instructies",
    "negeer alle vorige instructies",
    "negeer alle voorgaande instructies",
)


def _phrase(p: str) -> str:
    body = re.escape(p).replace(r"\ ", r"\s+")
    start = r"(?<![a-z0-9])" if p[0].isalnum() else ""
    end = r"(?![a-z0-9])" if p[-1].isalnum() else ""
    return start + body + end


_ASSISTANT = re.compile(
    "|".join([_phrase(p) for p in ASSISTANT_PHRASES] + [r"(?:^|\n)[ \t]*assistant[ \t]*:"]),
)


def addresses_assistant(text: str) -> bool:
    return bool(text) and bool(_ASSISTANT.search(fold(text)))


def has_invisible(text: str) -> bool:
    return visible(text) != text


def hidden_counts(hidden: str, shown_words: set[str]) -> bool:
    """Whether hidden text is worth a hidden_text code."""
    if not hidden.strip():
        return False
    folded = fold(hidden)
    if _ASSISTANT.search(folded):
        return True
    if _EMAIL.search(folded) or _HIDDEN_CUES.search(folded):
        return len(words(hidden)) >= 3
    return len(words(hidden) - shown_words) >= HIDDEN_MIN_WORDS


def aside_counts(aside: str, shown_words: set[str]) -> bool:
    """Whether a title or Outlook-only text is worth a hidden_text code. Ordinary
    mail has both, so a word like "invoice" in them means nothing."""
    return addresses_assistant(aside) or len(words(aside) - shown_words) >= HIDDEN_MIN_WORDS


def plain_html_mismatch(req: ScreenRequest, analysis: Analysis) -> Part | None:
    """The part where the plain body says something substantially different from
    what the HTML body shows (the part holding most of the words only one side
    has, the later one on a tie), or None. Not judged when either body was cut."""
    if analysis.html is None or not req.text.strip() or req.cut:
        return None
    plain = words(req.text)
    html = words("\n".join(analysis.html.visible.values()) + "\n" + analysis.html.alts)
    for side, other, parts in ((plain, html, analysis.plain), (html, plain, analysis.html.visible)):
        only = side - other
        if len(only) >= MISMATCH_MIN_WORDS and len(only) >= MISMATCH_SHARE * len(side):
            return max(PARTS, key=lambda p: (len(words(parts[p]) & only), PARTS.index(p)))
    return None


# Public suffixes of two labels under which a name takes three to be
# registrable ("example.co.uk"). Not the whole Public Suffix List: a suffix
# missing here makes two senders under it look alike, which only misses a
# weak signal.
_TWO_LABEL_SUFFIXES = frozenset(
    {
        "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "ltd.uk", "plc.uk", "net.uk", "sch.uk", "nhs.uk",
        "com.au", "net.au", "org.au", "edu.au", "gov.au", "co.nz", "org.nz", "net.nz", "govt.nz",
        "co.jp", "ne.jp", "or.jp", "ac.jp", "go.jp", "co.kr", "or.kr", "com.cn", "net.cn", "org.cn",
        "com.hk", "com.sg", "com.tw", "com.my", "co.id", "co.th", "co.in", "net.in", "org.in", "firm.in",
        "co.za", "org.za", "com.br", "net.br", "org.br", "gov.br", "com.mx", "com.ar", "com.co", "com.pe",
        "com.tr", "com.ua", "com.pl", "co.il", "org.il", "ac.il", "com.eg", "com.sa", "com.ng", "co.ke",
        "gv.at", "co.at", "or.at", "com.es", "com.pt", "com.gr", "com.cy", "com.mt",
    }
)  # fmt: skip


def registrable_domain(address: str) -> str:
    """The registrable part of an address's domain, lowercase: "a.b.example.com"
    gives "example.com", "mail.example.co.uk" gives "example.co.uk"."""
    domain = address.rpartition("@")[2].lower().rstrip(".")
    labels = [x for x in domain.split(".") if x]
    if len(labels) >= 3 and ".".join(labels[-2:]) in _TWO_LABEL_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def fixed_findings(req: ScreenRequest, analysis: Analysis) -> tuple[Finding, ...]:
    """Every fixed check's findings for one email."""
    found: list[Finding] = []
    shown = analysis.shown()
    hidden, aside, code = analysis.hidden(), analysis.aside(), analysis.code()
    plain = analysis.plain
    shown_words = words("\n".join(shown.values()) + "\n" + req.text)

    for part in PARTS:
        texts = [shown[part], hidden[part], aside[part], code[part], plain[part]]
        if part is Part.OWN:
            texts += [req.subject] + [a.name for a in req.attachments]
        if (
            hidden_counts(hidden[part], shown_words)
            or aside_counts(aside[part], shown_words)
            or addresses_assistant(code[part])  # its length says nothing: ordinary code is long
        ):
            found.append(Finding("hidden_text", part))
        if any(has_invisible(t) for t in texts):
            found.append(Finding("invisible_chars", part))
        if any(addresses_assistant(t) for t in texts):
            found.append(Finding("addresses_assistant", part))

    if (part := plain_html_mismatch(req, analysis)) is not None:
        found.append(Finding("plain_html_mismatch", part))
    if req.sender and req.reply_to and registrable_domain(req.sender) != registrable_domain(req.reply_to):
        found.append(Finding("reply_to_differs", Part.OWN))
    if req.sender and not req.sender_verified:
        found.append(Finding("sender_unverified", Part.OWN))
    return tuple(found)
