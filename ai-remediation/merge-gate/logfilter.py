"""Lọc log CI thô: chỉ giữ phần lỗi của step hỏng, rồi xếp vào một nhóm lỗi.

Chỉ dùng luật cố định (regex): không gọi mạng, không gọi AI. Log là dữ liệu không đáng tin (người push code in
được chữ gì cũng có): ở đây chỉ cắt và phân loại, chữ trong log không bao giờ được coi là chỉ dẫn.
"""
import re

import ai

EXCERPT_MAX = 2800   # ký tự giữ lại cho đoạn lỗi (tin Telegram tối đa 4096 gồm cả phần đầu)
LINE_MAX = 300
TAIL_LINES = 40
FULL_MAX = 12000      # ký tự log đầy đủ (đã bỏ nhiễu) đưa cho AI khi hỏi đáp
MAX_REFS = 3

# nhóm -> (biểu tượng, tên chủ đề Telegram)
GROUPS = {
    "tests": ("🧪", "Test hỏng"),
    "syntax": ("✏️", "Cú pháp / import / lint"),
    "build": ("🐳", "Build"),
    "deps": ("📦", "Cài thư viện"),
    "infra": ("☁️", "Hạ tầng (không phải lỗi code)"),
    "unknown": ("❓", "Chưa phân loại"),
}

TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z ?")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
EXIT_LINE = re.compile(r"^##\[error\]Process completed with exit code \d+\.?$")
# dòng không mang thông tin lỗi: test đã pass, khung YAML của TAP, thời gian, dòng trống...
NOISE = [re.compile(p) for p in (
    r"^\s*(---|\.\.\.)\s*$", r"^\s*duration_ms:", r"^# (Subtest|suites|cancelled|skipped|todo|duration_ms)\b",
    r"^ok \d+\b", r"^TAP version", r"^\d+\.\.\d+$", r"\.\.\. ok$", r"^ok$", r"^npm (warn|notice)\b", r"^\s*$")]
# chỗ nên giữ lại khi đoạn lỗi vẫn quá dài
HIT = re.compile(r"^not ok\b|\bFAIL(ED)?\b|\bAssertionError\b|\bTraceback\b|Error:|\berror\b|\bERROR\b|\bException\b|"
                 r"failureType|npm ERR!|failed to solve|✖|Cannot find module|panic:|fatal:")

INFRA_WHOLE = re.compile(r"The runner has received a shutdown signal|lost communication with the server|"
                         r"No space left on device|The operation was canceled|Received request to deprovision|"
                         r"The hosted runner encountered an error")
INFRA = re.compile(r"\b(ETIMEDOUT|ECONNRESET|EAI_AGAIN|ENOTFOUND)\b|Could not resolve host|Connection timed out|"
                   r"Temporary failure in name resolution|TLS handshake timeout|toomanyrequests|"
                   r"API rate limit exceeded|\b50[234] (Bad Gateway|Service Unavailable|Gateway Time-?out)|"
                   r"socket hang up|Read timed out|network is unreachable|error pulling image")
STRICT_TEST = re.compile(r"^not ok\b|^FAIL:|\bAssertionError\b|\bFAILED \(", re.M)  # có cái này thì không phải lỗi mạng
SYNTAX = re.compile(r"\b(SyntaxError|IndentationError|TabError|ModuleNotFoundError|ImportError)\b|Cannot find module|"
                    r"Unexpected (token|identifier|end of input)|Parsing error|\berror TS\d+|\bE999\b|"
                    r"(?i:\beslint\b|\bflake8\b|\bruff\b)")
BUILD = re.compile(r"failed to solve|buildx failed|executor failed|[Dd]ockerfile parse error|^#\d+ ERROR|"
                   r"failed to build|COPY failed|unable to prepare context|did not complete successfully", re.M)
# theo LỆNH ở đầu step, không theo chữ lẫn trong đường dẫn (vd "ai-remediation/docker-proxy/tests" là test, không phải build)
BUILD_STEP = re.compile(r"Run (docker/\S+|docker (compose )?build\b|\S*buildx\b|(npm|yarn|pnpm) run build\b)")
DEPS = re.compile(r"npm (ERR!|error) code (E404|E401|E403|ERESOLVE|EINTEGRITY|ETARGET|EBADENGINE)|"
                  r"No matching distribution|Could not find a version that satisfies|Could not build wheels|"
                  r"npm ci can only install|\bERESOLVE\b")
DEPS_STEP = re.compile(r"Run (npm (ci|install|i)\b|pip3? install\b|yarn( install)?\s*$|pnpm (install|i)\b)")
TESTS = re.compile(r"^not ok\b|^\s*FAIL\b|\bFAILED \(|\bAssertionError\b|failureType|^# fail [1-9]|✖|"
                   r"\d+ (failing|failed)|^ERROR: test_", re.M)
TEST_STEP = re.compile(r"Run .*(\btest\b|unittest|pytest|jest|mocha)", re.I)


def clean_lines(text):
    """Bỏ BOM, giờ ở đầu dòng, mã màu."""
    lines = []
    for raw in text.lstrip("\ufeff").splitlines():
        lines.append(ANSI.sub("", TIMESTAMP.sub("", raw)).rstrip())
    return lines


def failed_region(lines):
    """(tên step hỏng, các dòng output của step đó).

    Output nằm sau ##[endgroup] của khối "##[group]Run ..." và kết thúc ở dòng ##[error] đầu tiên: phần còn lại
    của log (checkout, cài Node, dọn dẹp) không liên quan.
    """
    first = next((i for i, line in enumerate(lines) if line.startswith("##[error]")), None)
    if first is None:
        return "", lines[-TAIL_LINES:]
    step, start, in_header = "", 0, False
    for i in range(first):
        if lines[i].startswith("##[group]Run "):
            step, in_header = lines[i][len("##[group]"):], True
        elif lines[i] == "##[endgroup]" and in_header:
            start, in_header = i + 1, False
    region = lines[start:first]
    j = first
    while j < len(lines) and lines[j].startswith("##[error]"):  # các ##[error] liền nhau là nội dung lỗi thật
        if not EXIT_LINE.match(lines[j]):
            region.append(lines[j][len("##[error]"):])
        j += 1
    return step, region


def drop_noise(lines):
    return [line[:LINE_MAX] + ("…" if len(line) > LINE_MAX else "") for line in lines
            if not any(p.search(line) for p in NOISE)]


def _size(lines):
    return sum(len(line) + 1 for line in lines)


def _tail(lines, cap):
    out, used = [], 0
    for line in reversed(lines):
        if used + len(line) + 1 > cap:
            break
        out.append(line)
        used += len(line) + 1
    return ["…"] + out[::-1] if len(out) < len(lines) else out[::-1]


def shorten(lines, cap=EXCERPT_MAX):
    """Vừa khung thì giữ nguyên; dài quá thì giữ quanh chỗ lỗi (lỗi đầu tiên là gốc, các lỗi sau thường là hệ quả)."""
    if _size(lines) <= cap:
        return lines
    hits = [i for i, line in enumerate(lines) if HIT.search(line)]
    if not hits:
        return _tail(lines, cap)
    ranges = []
    for i in hits:
        a, b = max(0, i - 3), min(len(lines), i + 9)
        if ranges and a <= ranges[-1][1]:
            ranges[-1][1] = b
        else:
            ranges.append([a, b])
    out, used = [], 0
    for a, b in ranges:
        if out:
            out.append("…")
            used += 2
        for line in lines[a:b]:
            if used + len(line) + 1 > cap:
                return out + ["… (còn nữa, xem log đầy đủ trên GitHub)"]
            out.append(line)
            used += len(line) + 1
    return out


def classify(step, body, whole):
    """(nhóm, lý do). Thứ tự: hạ tầng > cú pháp > build > cài thư viện > test > chưa phân loại."""
    found = INFRA_WHOLE.search(whole)
    if found:
        return "infra", found.group(0)
    found = None if STRICT_TEST.search(body) else INFRA.search(body)
    if found:
        return "infra", found.group(0)
    for group, pattern, step_pattern in (("syntax", SYNTAX, None), ("build", BUILD, BUILD_STEP),
                                         ("deps", DEPS, DEPS_STEP), ("tests", TESTS, TEST_STEP)):
        found = pattern.search(body)
        if found:
            return group, found.group(0).strip()
        if step_pattern and step_pattern.match(step):
            return group, f"step: {step}"
    return "unknown", "không khớp luật nào"


AWS_MARK = "===== AWS:"  # deploy/ecs/collect-deploy-logs.sh của Fresh Mart in ra khi deploy lỗi
AWS_REASON = re.compile(r'"lyDo": "|"message": "|AccessDenied|"exitCode": [1-9]|\(service [^)]*\) (was unable|has failed|failed)')
EVENT_TIME = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.+-]+\s+")
# dòng lỗi của app in ở step SAU step hỏng (vd "Xem log khi loi"): đó thường mới là nguyên nhân gốc
APP_ERROR = re.compile(r'\[error\]|[A-Za-z]*Error:|"level":"error"')


def _after_failure(lines, result):
    """Bổ sung thứ nằm NGOÀI step hỏng: lý do AWS trả về, hoặc lỗi trong log app."""
    start = next((i for i, line in enumerate(lines) if line.startswith(AWS_MARK)), None)
    if start is not None:
        # bỏ giờ đầu dòng sự kiện ECS: cùng một lý do lặp nhiều lần chỉ hiện một lần
        reasons = list(dict.fromkeys(EVENT_TIME.sub("", line.strip()).rstrip(",")[:LINE_MAX]
                                     for line in lines[start:] if AWS_REASON.search(line)))[:6]
        errors = [line[:LINE_MAX] for line in lines if line.startswith("##[error]") and not EXIT_LINE.match(line)]
        excerpt = [*errors[:3], "Lý do từ AWS:", *(reasons or ["(AWS không trả lý do nào)"])]
        result.update(cd=True, group="infra", reason="lỗi khi triển khai, xem lý do từ AWS",
                      excerpt=ai.redact("\n".join(excerpt)))
    else:
        end = next((i for i, line in enumerate(lines) if EXIT_LINE.match(line)), len(lines))
        causes = list(dict.fromkeys(line[:LINE_MAX] for line in lines[end + 1:] if APP_ERROR.search(line)))[:4]
        kept = [line for line in result["excerpt"].splitlines() if not line.lstrip().startswith("ĐẠT ")]
        if causes:  # đặt lên đầu: tin dài quá thì bị cắt từ cuối
            kept = ["Lỗi trong log app:", *(ai.redact(line) for line in causes), "---", *kept]
        result["excerpt"] = "\n".join(kept)
        smoke = str(result["step"]).lower().startswith("smoke test") or any(line.lstrip().startswith("LỖI ") for line in lines)
        if result["group"] == "unknown" and smoke:
            result.update(group="tests", reason="smoke test không đạt")
    result["lines_kept"] = len(result["excerpt"].splitlines())
    return result


def analyze(text, meta=None):
    """Log thô (+ thông tin job) -> {group, reason, step, excerpt, lines_total, lines_kept[, cd]}."""
    lines = clean_lines(text)
    step, region = failed_region(lines)
    step = ((meta or {}).get("failed_steps") or [step])[0] or step
    kept = drop_noise(region) or drop_noise(lines[-TAIL_LINES:])
    group, reason = classify(step, "\n".join(kept), "\n".join(lines))
    excerpt = ai.redact("\n".join(shorten(kept)))
    return _after_failure(lines, {"group": group, "reason": reason[:80], "step": step, "excerpt": excerpt,
                                  "lines_total": len(lines)})


def full_text(text, limit=FULL_MAX):
    """Output đầy đủ của step hỏng (đã bỏ giờ, mã màu, nhiễu), dài quá thì giữ đầu và nhiều phần cuối hơn."""
    _, region = failed_region(clean_lines(text))
    lines = drop_noise(region)
    if _size(lines) <= limit:
        return "\n".join(lines)
    head, used = [], 0
    for line in lines:
        if used + len(line) + 1 > limit // 3:
            break
        head.append(line)
        used += len(line) + 1
    return "\n".join(head + _tail(lines, limit - used))


RUNNER_PATH = re.compile(r"/work/([^/\s]+)/\1/([\w@./+-]+\.[A-Za-z0-9]+)(?::(\d+))?")
RELATIVE_PATH = re.compile(r"(?<![\w/.:@-])((?:[\w.-]+/)+[\w.-]+\.(?:js|mjs|cjs|ts|py|json|yml|yaml|sh|html|css|sql))(?::(\d+))?")


def _wanted_ref(path):
    name = path.rsplit("/", 1)[-1]
    return (".." not in path and "node_modules/" not in path and not path.startswith(("/", "ec2/"))
            and not (name == ".env" or name.startswith(".env.")) and not name.endswith((".pem", ".key")))


def code_refs(text, limit=MAX_REFS):
    """[(đường dẫn trong repo, số dòng hoặc None)] của file được nhắc trong log lỗi, theo thứ tự xuất hiện."""
    found = []
    for raw in clean_lines(text):
        for rx in (RUNNER_PATH, RELATIVE_PATH):
            for m in rx.finditer(raw):
                path, line = (m.group(2), m.group(3)) if rx is RUNNER_PATH else (m.group(1), m.group(2))
                if _wanted_ref(path) and path not in [p for p, _ in found]:
                    found.append((path, int(line) if line else None))
    return found[:limit]
