"""Hindi texts sent to users. Kept in one place so they are easy to review."""

WELCOME = (
    "नमस्ते! मैं गर्महाट बॉट हूँ।\n"
    "अगर कोई ठंड में बाहर सो रहा है, तो हिंदी में एक वॉइस नोट भेजें: "
    "कौन सा इलाका है और पास की कोई पहचान की जगह क्या है।"
)
ASK_FOR_VOICE = "कृपया हिंदी में वॉइस नोट भेजें: इलाका और पास की पहचान की जगह बताएँ।"
VOICE_RECEIVED = "आपका वॉइस नोट मिल गया है। कृपया थोड़ा इंतज़ार करें।"
VOICE_TOO_LONG = "वॉइस नोट बहुत लंबा है। कृपया 2 मिनट से छोटा संदेश भेजें।"
PROCESSING_FAILED = "माफ़ कीजिए, आपका वॉइस नोट सहेजने में दिक्कत हुई। कृपया दोबारा भेजें।"

ASK_AREA = (
    "कृपया बताइए, यह कौन सा इलाका है? पास की कोई पहचान की जगह भी बताएँ। "
    "आप टेक्स्ट लिखकर या वॉइस नोट भेजकर जवाब दे सकते हैं।"
)
AREA_UNKNOWN_GIVE_UP = (
    "माफ़ कीजिए, इलाका साफ़ नहीं हो पाया, इसलिए हम अभी स्वयंसेवक नहीं खोज सकते। "
    "इलाके का नाम बताकर नया वॉइस नोट भेजें। आपात स्थिति में 112 पर कॉल करें।"
)
FOLLOWUP_RECEIVED = "आपका जवाब मिल गया है। कृपया थोड़ा इंतज़ार करें।"
UNKNOWN_VALUE = "पता नहीं"
URGENCY_HINDI = {"high": "बहुत ज़रूरी", "medium": "सामान्य", "low": "कम", "unknown": UNKNOWN_VALUE}


def details_saved(area, landmark, people_count, urgency, demo=False):
    """Hindi summary of what we understood, so the reporter can spot mistakes."""
    return (DEMO_NOTICE if demo else "") + (
        "जानकारी दर्ज हो गई है:\n"
        f"इलाका: {area}\n"
        f"पहचान की जगह: {landmark or UNKNOWN_VALUE}\n"
        f"लोगों की संख्या: {people_count if people_count else UNKNOWN_VALUE}\n"
        f"ज़रूरत: {URGENCY_HINDI.get(urgency, UNKNOWN_VALUE)}"
    )


DEMO_NOTICE = "[डेमो मोड: यह नमूना जानकारी है, आपकी आवाज़ से नहीं निकाली गई]\n"

# ---- location ----
BUTTON_SHARE_LOCATION = "📍 अपनी लोकेशन भेजें"
LOCATION_HINT = "\nअगर आप उसी जगह पर हैं, तो नीचे का बटन दबाकर लोकेशन भेजें, ताकि स्वयंसेवक आसानी से पहुँच सके।"
LOCATION_KEYBOARD = {
    "keyboard": [[{"text": BUTTON_SHARE_LOCATION, "request_location": True}]],
    "resize_keyboard": True,
    "one_time_keyboard": True,
}
NO_KEYBOARD = {"remove_keyboard": True}
LOCATION_SAVED = "लोकेशन मिल गई। धन्यवाद! स्वीकार करने वाले स्वयंसेवक को यह भेजी जाएगी।"
LOCATION_NO_REQUEST = "इस लोकेशन से जोड़ने के लिए कोई खुला अनुरोध नहीं है। पहले वॉइस नोट भेजें।"

# ---- volunteers ----
VOLUNTEER_USAGE = (
    "स्वयंसेवक के रूप में जुड़ने के लिए ऐसे लिखें:\n"
    "/volunteer नाम, इलाका, कंबल की संख्या\n"
    "उदाहरण: /volunteer रवि, सेक्टर 15, 5"
)
ADD_USAGE = "कंबल जोड़ने के लिए ऐसे लिखें: /add 10"
ADD_REFUSED = "कंबल नहीं जोड़े जा सके। पहले /volunteer से दर्ज हों। एक स्वयंसेवक के पास अधिकतम 500 कंबल दर्ज हो सकते हैं।"
BUTTON_ACCEPT = "स्वीकार करें"
BUTTON_DECLINE = "मना करें"
OFFER_ACCEPTED = "आपने स्वीकार किया। धन्यवाद! कृपया जल्दी पहुँचें।"
OFFER_DECLINED = "आपने मना किया। कोई बात नहीं, धन्यवाद।"
OFFER_EXPIRED = "समय खत्म हो गया, इसलिए यह अनुरोध किसी और को भेजा गया।"
OFFER_NO_LONGER_OPEN = "यह प्रस्ताव अब उपलब्ध नहीं है (समय खत्म हुआ या आप पहले जवाब दे चुके हैं)।"
OFFER_LOW_STOCK = "आपके पास ज़रूरत भर कंबल नहीं बचे हैं, इसलिए यह अनुरोध अगले स्वयंसेवक को भेजा गया।"
OFFER_REQUEST_TAKEN = "यह अनुरोध अब उपलब्ध नहीं है।"

# ---- reporter outcome ----
NO_VOLUNTEER = (
    "माफ़ कीजिए, अभी कोई स्वयंसेवक कंबल लेकर नहीं पहुँच पाया। हमने जवाब नहीं पाया या आपके इलाके में कोई नहीं मिला। "
    "आपात स्थिति में 112 पर कॉल करें।"
)


def volunteer_saved(name, area, blankets):
    return f"धन्यवाद {name}! आप {area} में {blankets} कंबल के साथ दर्ज हो गए हैं।"


def stock_added(name, added, total):
    return f"{name}, {added} कंबल जोड़ दिए गए। अब आपके पास {total} कंबल हैं।"


def volunteer_replaced(old_name, old_area, old_blankets):
    return (
        f"ध्यान दें: इस Telegram खाते पर पहले {old_name} ({old_area}, {old_blankets} कंबल) दर्ज थे। "
        "एक खाते से एक ही स्वयंसेवक दर्ज होता है। दूसरे स्वयंसेवक अपने फ़ोन से जुड़ें।"
    )


def volunteer_offer(area, landmark, people_count, blankets_needed):
    return (
        "ठंड में कोई मदद का इंतज़ार कर रहा है।\n"
        f"इलाका: {area}\n"
        f"पहचान की जगह: {landmark or UNKNOWN_VALUE}\n"
        f"लोगों की संख्या: {people_count if people_count else UNKNOWN_VALUE}\n"
        f"कंबल चाहिए: {blankets_needed}\n"
        "क्या आप कंबल दे सकते हैं?"
    )


def reporter_assigned(volunteer_name):
    return f"अच्छी खबर: {volunteer_name} कंबल लेकर आ रहे हैं।"

# ---- coordinator ----
COORDINATOR_TOLD = "\nआपकी रिपोर्ट हमारे समन्वयक (coordinator) को भेज दी गई है।"


def coordinator_alert(area, landmark, people_count, urgency):
    return (
        "⚠️ कोई स्वयंसेवक नहीं मिला। कृपया मदद भेजें।\n"
        f"इलाका: {area or UNKNOWN_VALUE}\n"
        f"पहचान की जगह: {landmark or UNKNOWN_VALUE}\n"
        f"लोगों की संख्या: {people_count or UNKNOWN_VALUE}\n"
        f"ज़रूरत: {URGENCY_HINDI.get(urgency, UNKNOWN_VALUE)}"
    )


def your_chat_id(chat_id):
    return f"आपकी Telegram chat ID: {chat_id}"

# ---- did it arrive? ----
BUTTON_YES = "हाँ, पहुँच गया"
BUTTON_NO = "नहीं पहुँचा"
ASK_CONFIRM = "क्या कंबल सच में पहुँच गए? अगर आप देख सकते हैं, तो बताएँ।"
CONFIRM_YES = "धन्यवाद! आपने पुष्टि की कि कंबल पहुँच गए।"
CONFIRM_NO = "बताने के लिए धन्यवाद। हमने इसे जाँच के लिए दर्ज कर लिया है।"
CONFIRM_CLOSED = "इस अनुरोध का जवाब पहले ही दर्ज हो चुका है।"


def complaint_alert(area, landmark, volunteer_name):
    return (
        "🔴 रिपोर्ट करने वाले के अनुसार कंबल नहीं पहुँचे। कृपया जाँच करें।\n"
        f"इलाका: {area or UNKNOWN_VALUE}\n"
        f"पहचान की जगह: {landmark or UNKNOWN_VALUE}\n"
        f"स्वयंसेवक: {volunteer_name or UNKNOWN_VALUE}"
    )

# ---- delivery ----
BUTTON_DELIVERED = "कंबल पहुँचा दिया"
DELIVERY_RECORDED = "दर्ज हो गया। आपकी सेवा के लिए धन्यवाद!"
DELIVERY_NO_LONGER_OPEN = "यह जानकारी अब दर्ज नहीं हो सकती (पहले ही दर्ज हो चुकी है या समय सीमा खत्म हो गई)।"
DELIVERY_UNCONFIRMED = (
    "हमें अभी तक यह पुष्टि नहीं मिली है कि कंबल पहुँचे हैं। "
    "अगर मदद नहीं पहुँची, तो नया वॉइस नोट भेजें या 112 पर कॉल करें।"
)
VOICE_UNAVAILABLE = "(आवाज़ संदेश नहीं बन सका, इसलिए लिखकर भेजा है।)"


def delivery_prompt(area, landmark):
    return (
        "कंबल पहुँचाने के बाद नीचे का बटन दबाएँ।\n"
        "(वैकल्पिक: 📎 → Location → Share Live Location भेजें, ताकि समन्वयक आपकी मदद कर सके।)\n"
        f"इलाका: {area}\n"
        f"पहचान की जगह: {landmark or UNKNOWN_VALUE}"
    )


def delivered_text(volunteer_name):
    """Said in the Polly voice message (and sent as text if the voice fails)."""
    return f"{volunteer_name} ने कंबल पहुँचा दिए हैं। आपकी मदद के लिए बहुत धन्यवाद।"

# ---- merged reports ----
MERGED_WHILE_SEARCHING = (
    "इसी जगह के लिए पहले से एक अनुरोध खुला है। आपकी जानकारी उससे जोड़ दी गई है, "
    "और आपको भी आगे की खबर मिलेगी।"
)
MERGED_WHILE_ASSIGNED = (
    "इसी जगह के लिए एक स्वयंसेवक पहले से आ रहे हैं। आपकी जानकारी उसी अनुरोध से जोड़ दी गई है, "
    "और कंबल पहुँचने पर आपको भी खबर मिलेगी।"
)
