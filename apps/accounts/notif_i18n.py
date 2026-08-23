"""
Multi-language rendering for Notification title/message.

Each notification is stored once in English (Notification.title /
Notification.message) plus a small `context` dict of the raw values
(order number, shop name, product name, amount, etc.) that were used to
build that English text. This module re-renders the same notification
in any supported language ('en', 'hi', 'ta', 'te') by plugging that
context into a per-language template for the notification's `notif_type`.

If a notif_type or a required context key is missing (e.g. notifications
created before this module existed, which only ever got context={}),
we fall back to the stored English title/message so nothing breaks.
"""

# Each entry: notif_type -> {lang: (title_template, message_template)}
# Templates use str.format() placeholders matching the keys passed in
# `context` when the notification was created (see Notification.notify_*
# call sites in accounts/shops/products views).
TEMPLATES = {

    'welcome': {
        'en': ("Welcome to GraminStock!",
               "Browse shops near you and start ordering fresh groceries, tools, and more."),
        'hi': ("ग्रामिनस्टॉक में आपका स्वागत है!",
               "अपने आस-पास की दुकानें देखें और ताज़ा किराना, औज़ार और अन्य सामान ऑर्डर करना शुरू करें।"),
        'ta': ("GraminStock-க்கு வரவேற்கிறோம்!",
               "உங்களுக்கு அருகிலுள்ள கடைகளைப் பார்வையிட்டு புதிய மளிகைப் பொருட்கள், கருவிகள் மற்றும் பலவற்றை ஆர்டர் செய்யத் தொடங்குங்கள்."),
        'te': ("GraminStock-కి స్వాగతం!",
               "మీ దగ్గరలోని దుకాణాలను చూసి తాజా కిరాణా సరుకులు, పనిముట్లు మరియు మరిన్నింటిని ఆర్డర్ చేయడం ప్రారంభించండి."),
    },

    'order_placed': {
        'en': ("Order placed",
               "Your order #{order_number} from {shop_name} has been placed."),
        'hi': ("ऑर्डर दिया गया",
               "{shop_name} से आपका ऑर्डर #{order_number} दे दिया गया है।"),
        'ta': ("ஆர்டர் செய்யப்பட்டது",
               "{shop_name} இலிருந்து உங்கள் ஆர்டர் #{order_number} செய்யப்பட்டது."),
        'te': ("ఆర్డర్ చేయబడింది",
               "{shop_name} నుండి మీ ఆర్డర్ #{order_number} చేయబడింది."),
    },

    'new_order': {
        'en': ("New order received",
               "New order #{order_number} from {customer_name} — ₹{amount}."),
        'hi': ("नया ऑर्डर मिला",
               "{customer_name} से नया ऑर्डर #{order_number} — ₹{amount}।"),
        'ta': ("புதிய ஆர்டர் வந்தது",
               "{customer_name} இடமிருந்து புதிய ஆர்டர் #{order_number} — ₹{amount}."),
        'te': ("కొత్త ఆర్డర్ వచ్చింది",
               "{customer_name} నుండి కొత్త ఆర్డర్ #{order_number} — ₹{amount}."),
    },

    'order_confirmed': {
        'en': ("Order confirmed",
               "Your order #{order_number} from {shop_name} has been confirmed by the shop."),
        'hi': ("ऑर्डर की पुष्टि हुई",
               "{shop_name} द्वारा आपका ऑर्डर #{order_number} की पुष्टि कर दी गई है।"),
        'ta': ("ஆர்டர் உறுதி செய்யப்பட்டது",
               "{shop_name} உங்கள் ஆர்டர் #{order_number} ஐ உறுதி செய்துள்ளது."),
        'te': ("ఆర్డర్ నిర్ధారించబడింది",
               "{shop_name} మీ ఆర్డర్ #{order_number}ని నిర్ధారించింది."),
    },

    'order_packed': {
        'en': ("Order packed",
               "Your order #{order_number} from {shop_name} has been packed and will be ready soon."),
        'hi': ("ऑर्डर पैक हो गया",
               "{shop_name} से आपका ऑर्डर #{order_number} पैक हो गया है और जल्द तैयार होगा।"),
        'ta': ("ஆர்டர் பேக் செய்யப்பட்டது",
               "{shop_name} இலிருந்து உங்கள் ஆர்டர் #{order_number} பேக் செய்யப்பட்டு விரைவில் தயாராகும்."),
        'te': ("ఆర్డర్ ప్యాక్ చేయబడింది",
               "{shop_name} నుండి మీ ఆర్డర్ #{order_number} ప్యాక్ చేయబడింది, త్వరలో సిద్ధమవుతుంది."),
    },

    'order_out_for_delivery': {
        'en': ("Out for delivery",
               "Your order #{order_number} from {shop_name} is out for delivery."),
        'hi': ("डिलीवरी के लिए निकल गया",
               "{shop_name} से आपका ऑर्डर #{order_number} डिलीवरी के लिए निकल गया है।"),
        'ta': ("டெலிவரிக்குக் கிளம்பிவிட்டது",
               "{shop_name} இலிருந்து உங்கள் ஆர்டர் #{order_number} டெலிவரிக்குக் கிளம்பிவிட்டது."),
        'te': ("డెలివరీకి బయలుదేరింది",
               "{shop_name} నుండి మీ ఆర్డర్ #{order_number} డెలివరీకి బయలుదేరింది."),
    },

    'order_delivered': {
        'en': ("Order delivered",
               "Your order #{order_number} from {shop_name} has been delivered. Enjoy!"),
        'hi': ("ऑर्डर डिलीवर हो गया",
               "{shop_name} से आपका ऑर्डर #{order_number} डिलीवर हो गया है। आनंद लें!"),
        'ta': ("ஆர்டர் டெலிவரி செய்யப்பட்டது",
               "{shop_name} இலிருந்து உங்கள் ஆர்டர் #{order_number} டெலிவரி செய்யப்பட்டது. மகிழுங்கள்!"),
        'te': ("ఆర్డర్ డెలివరీ చేయబడింది",
               "{shop_name} నుండి మీ ఆర్డర్ #{order_number} డెలివరీ చేయబడింది. ఆనందించండి!"),
    },

    'order_cancelled': {
        'en': ("Order cancelled",
               "Your order #{order_number} from {shop_name} was cancelled by the shop."),
        'hi': ("ऑर्डर रद्द हो गया",
               "{shop_name} द्वारा आपका ऑर्डर #{order_number} रद्द कर दिया गया है।"),
        'ta': ("ஆர்டர் ரத்து செய்யப்பட்டது",
               "{shop_name} உங்கள் ஆர்டர் #{order_number} ஐ ரத்து செய்துள்ளது."),
        'te': ("ఆర్డర్ రద్దు చేయబడింది",
               "{shop_name} మీ ఆర్డర్ #{order_number}ని రద్దు చేసింది."),
    },

    'order_cancelled_by_customer': {
        'en': ("Order cancelled by customer",
               "Order #{order_number} was cancelled by {customer_name}."),
        'hi': ("ग्राहक ने ऑर्डर रद्द किया",
               "ऑर्डर #{order_number} को {customer_name} ने रद्द कर दिया।"),
        'ta': ("வாடிக்கையாளர் ஆர்டரை ரத்து செய்தார்",
               "ஆர்டர் #{order_number} ஐ {customer_name} ரத்து செய்துள்ளார்."),
        'te': ("కస్టమర్ ఆర్డర్‌ను రద్దు చేశారు",
               "ఆర్డర్ #{order_number}ని {customer_name} రద్దు చేశారు."),
    },

    'new_offer': {
        'en': ("New offer for you",
               "{shop_name} just added a new offer: {offer_title} ({discount_percent}% off)!"),
        'hi': ("आपके लिए नया ऑफर",
               "{shop_name} ने अभी एक नया ऑफर जोड़ा है: {offer_title} ({discount_percent}% छूट)!"),
        'ta': ("உங்களுக்கான புதிய சலுகை",
               "{shop_name} ஒரு புதிய சலுகையைச் சேர்த்துள்ளது: {offer_title} ({discount_percent}% தள்ளுபடி)!"),
        'te': ("మీ కోసం కొత్త ఆఫర్",
               "{shop_name} ఇప్పుడే కొత్త ఆఫర్‌ను జోడించింది: {offer_title} ({discount_percent}% తగ్గింపు)!"),
    },

    'back_in_stock': {
        'en': ("Back in stock",
               "{product_name} is back in stock!"),
        'hi': ("फिर से स्टॉक में है",
               "{product_name} फिर से स्टॉक में उपलब्ध है!"),
        'ta': ("மீண்டும் கையிருப்பில் உள்ளது",
               "{product_name} மீண்டும் கையிருப்பில் உள்ளது!"),
        'te': ("మళ్లీ స్టాక్‌లో ఉంది",
               "{product_name} మళ్లీ స్టాక్‌లో అందుబాటులో ఉంది!"),
    },

    'low_stock': {
        'en': ("Low stock alert",
               "{product_name} is running low — only {stock} left."),
        'hi': ("कम स्टॉक चेतावनी",
               "{product_name} कम स्टॉक में है — केवल {stock} बचे हैं।"),
        'ta': ("குறைந்த கையிருப்பு எச்சரிக்கை",
               "{product_name} குறைவாக உள்ளது — {stock} மட்டுமே மீதம் உள்ளது."),
        'te': ("తక్కువ స్టాక్ హెచ్చరిక",
               "{product_name} తక్కువగా ఉంది — కేవలం {stock} మాత్రమే మిగిలి ఉంది."),
    },

    'out_of_stock': {
        'en': ("Out of stock",
               "{product_name} is now out of stock."),
        'hi': ("स्टॉक खत्म",
               "{product_name} अब स्टॉक में नहीं है।"),
        'ta': ("கையிருப்பு இல்லை",
               "{product_name} இப்போது கையிருப்பில் இல்லை."),
        'te': ("స్టాక్ లేదు",
               "{product_name} ఇప్పుడు స్టాక్‌లో లేదు."),
    },

    'account_approved': {
        'en': ("Account approved!",
               "Your shop has been approved and is now live on GraminStock."),
        'hi': ("खाता स्वीकृत!",
               "आपकी दुकान स्वीकृत हो गई है और अब GraminStock पर लाइव है।"),
        'ta': ("கணக்கு அங்கீகரிக்கப்பட்டது!",
               "உங்கள் கடை அங்கீகரிக்கப்பட்டு இப்போது GraminStock-இல் செயலில் உள்ளது."),
        'te': ("ఖాతా ఆమోదించబడింది!",
               "మీ దుకాణం ఆమోదించబడింది మరియు ఇప్పుడు GraminStock‌లో లైవ్‌లో ఉంది."),
    },
}


def render_notification(notif_type, language, context, fallback_title, fallback_message):
    """
    Return (title, message) for `notif_type` rendered in `language`
    ('en', 'hi', 'ta', 'te'), using `context` to fill in the template.

    Falls back to (fallback_title, fallback_message) -- the English text
    stored on the Notification row -- if the notif_type isn't known, the
    language isn't available, or a context key the template needs wasn't
    saved (e.g. legacy rows created with context={}).
    """
    context = context or {}
    entry = TEMPLATES.get(notif_type)
    if not entry:
        return fallback_title, fallback_message

    title_tpl, message_tpl = entry.get(language) or entry.get('en', (None, None))
    if title_tpl is None:
        return fallback_title, fallback_message

    try:
        title = title_tpl.format(**context)
        message = message_tpl.format(**context)
    except (KeyError, IndexError):
        return fallback_title, fallback_message

    return title, message