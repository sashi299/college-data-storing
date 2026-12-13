"""English / Telugu UI strings. Numbers, formulas and codes stay English.

Scope (honest): navigation chrome, login/logout, page banners, the Phase 2
risk page, change-password, and common error messages are translated.
Long explanatory paragraphs (definitions, how-calculated) remain English
to avoid mistranslating policy wording — the toggle never changes a number.
"""

STRINGS = {
    "en": {
        "login": "Log in", "logout": "Log out", "username": "Username",
        "password": "Password", "language": "Language",
        "invalid_login": "Invalid username/password.",
        "session_timeout": "Session timed out. Please log in again.",
        "demo_banner": "DEMO DATA — synthetic records only. Not real student data.",
        "pilot_banner": "PILOT MODE - real data, local only.",
        "change_pw_title": "Change Password",
        "current_pw": "Current password", "new_pw": "New password",
        "confirm_pw": "Confirm new password", "change_pw_btn": "Change password",
        "pw_mismatch": "New passwords do not match.",
        "pw_too_short": "New password must be at least 8 characters.",
        "pw_wrong": "Current password is wrong — password not changed.",
        "pw_changed": "Password changed. Use it from now on.",
        "needs_conversation": "needs a conversation",
        "risk_estimate_note": "Estimate only — supportive conversation priority, never a label on the student.",
        "insufficient_data": "Insufficient data — no model trained. Rule observations only.",
    },
    "te": {
        "login": "లాగిన్", "logout": "లాగిఅవుట్", "username": "యూజర్ పేరు",
        "password": "పాస్‌వర్డ్", "language": "భాష",
        "invalid_login": "తప్పు యూజర్ పేరు/పాస్‌వర్డ్.",
        "session_timeout": "సెషన్ గడువు ముగిసింది. దయచేసి మళ్లీ లాగిన్ చేయండి.",
        "demo_banner": "డెమో డేటా — కృత్రిమ రికార్డులు మాత్రమే. నిజమైన విద్యార్థి డేటా కాదు.",
        "pilot_banner": "పైలట్ మోడ్ - నిజమైన డేటా, స్థానికంగా మాత్రమే.",
        "change_pw_title": "పాస్‌వర్డ్ మార్చండి",
        "current_pw": "ప్రస్తుత పాస్‌వర్డ్", "new_pw": "కొత్త పాస్‌వర్డ్",
        "confirm_pw": "కొత్త పాస్‌వర్డ్ నిర్ధారించండి", "change_pw_btn": "పాస్‌వర్డ్ మార్చండి",
        "pw_mismatch": "కొత్త పాస్‌వర్డ్‌లు సరిపోవు.",
        "pw_too_short": "కొత్త పాస్‌వర్డ్ కనీసం 8 అక్షరాలు ఉండాలి.",
        "pw_wrong": "ప్రస్తుత పాస్‌వర్డ్ తప్పు — మార్చలేదు.",
        "pw_changed": "పాస్‌వర్డ్ మార్చబడింది. ఇకపై దీన్నే వాడండి.",
        "needs_conversation": "సంభాషణ అవసరం",
        "risk_estimate_note": "అంచనా మాత్రమే — సహాయక సంభాషణ ప్రాధాన్యత, విద్యార్థిపై ముద్ర కాదు.",
        "insufficient_data": "తగినంత డేటా లేదు — మోడల్ శిక్షణ లేదు. నియమ ఆధారిత గమనికలు మాత్రమే.",
    },
}

# Plain-language factor sentences: feature -> (en, te) for the risk-raising direction.
FACTOR_TEXT = {
    "attendance_pct_latest": (
        "Attendance is low in the latest semester",
        "తాజా సెమిస్టర్‌లో హాజరు తక్కువగా ఉంది"),
    "marks_trend": (
        "Marks fell compared with the previous semester",
        "మునుపటి సెమిస్టర్‌తో పోలిస్తే మార్కులు తగ్గాయి"),
    "latest_avg_pct": (
        "Latest average marks are low",
        "తాజా సగటు మార్కులు తక్కువగా ఉన్నాయి"),
    "prev_backlog_count": (
        "There were backlogs in the previous semester",
        "మునుపటి సెమిస్టర్‌లో బ్యాక్‌లాగ్‌లు ఉన్నాయి"),
    "min_subject_pct_latest": (
        "One subject score is very low in the latest semester",
        "తాజా సెమిస్టర్‌లో ఒక సబ్జెక్ట్ స్కోరు చాలా తక్కువగా ఉంది"),
    "attendance_trend": (
        "Attendance is falling compared with the previous semester",
        "మునుపటి సెమిస్టర్‌తో పోలిస్తే హాజరు తగ్గుతోంది"),
    "latest_backlog_count": (
        "There is a backlog in the latest semester",
        "తాజా సెమిస్టర్‌లో బ్యాక్‌లాగ్ ఉంది"),
    "prev_avg_pct": (
        "Previous average marks were low",
        "మునుపటి సగటు మార్కులు తక్కువగా ఉన్నాయి"),
}


def t(key, lang="en"):
    lang = lang if lang in STRINGS else "en"
    return STRINGS[lang].get(key, STRINGS["en"].get(key, key))


def factor_text(feature, lang="en"):
    pair = FACTOR_TEXT.get(feature)
    if not pair:
        return feature
    return pair[1] if lang == "te" else pair[0]
