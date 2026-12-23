from __future__ import annotations

import re

SUPPORTED_LANGUAGES = ("en", "hi", "hinglish", "ta")

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_TAMIL_RE = re.compile(r"[\u0B80-\u0BFF]")
_HINGLISH_MARKERS_RE = re.compile(
    r"\b("
    r"haan|haa|han|nahi|nhi|kal|parso|aaj|subah|dopahar|shaam|sham|"
    r"theek|thik|sahi|galat|ghar|bhej|bhejo|karo|kardo|karna|hoga|hai|hoon|hu|tha|thi|"
    r"mera|meri|mere|maine|aap|tum|kya|kyun|kyu|kaise|kab|paas|ke\s+paas|chahiye|chahie|"
    r"le\s+lunga|le\s+lungi|le\s+jao|wapas|band|bhejna|pehle|toh|bhi|abhi|pagal|bekaar|bekar|dimaag|mat|khao"
    r")\b",
    re.IGNORECASE,
)


def detect_language(text: str, default: str = "en") -> str:
    """Detect customer message language among en, hi, hinglish, and ta."""
    if not text or not text.strip():
        return default
    if _TAMIL_RE.search(text):
        return "ta"
    if _DEVANAGARI_RE.search(text):
        return "hi"
    stripped = text.strip().lower()
    if stripped in ("stop", "unsubscribe"):
        return default if default in SUPPORTED_LANGUAGES else "en"
    if _HINGLISH_MARKERS_RE.search(stripped):
        return "hinglish"
    # Keep prior language if message is purely numbers (e.g. pincode correction "411021")
    if re.fullmatch(r"[\d\s,.\-]+", stripped):
        return default if default in SUPPORTED_LANGUAGES else "en"
    return "en"


def normalize_language(lang: str | None) -> str:
    if not lang:
        return "en"
    norm = lang.strip().lower()
    if norm in SUPPORTED_LANGUAGES:
        return norm
    if norm.startswith("hi"):
        return "hi"
    if norm.startswith("ta"):
        return "ta"
    return "en"


_MESSAGES: dict[str, dict[str, str]] = {
    "greeting_not_reachable": {
        "en": "Hi, we tried delivering your {brand} order ({awb}) but could not reach you. Would you like us to re-attempt delivery? Please share a preferred day (today to 3 days ahead, no Sundays) and slot (morning, afternoon, or evening).",
        "hi": "नमस्ते, हम आपका {brand} ऑर्डर ({awb}) डिलीवर करने की कोशिश कर रहे थे लेकिन संपर्क नहीं हो सका। क्या हम दोबारा डिलीवरी करें? कृपया आज से 3 दिनों के भीतर (रविवार छोड़कर) पसंदीदा दिन और समय (सुबह, दोपहर, या शाम) बताएं।",
        "hinglish": "Namaste, hum aapka {brand} order ({awb}) deliver karne ki koshish kar rahe the par contact nahi ho paya. Kya hum dobara delivery attempt karein? Please aaj se 3 din ke andar (Sunday chhodkar) din aur slot (subah, dopahar, ya shaam) batayein.",
        "ta": "வணக்கம், உங்கள் {brand} ஆர்டரை ({awb}) டெலிவரி செய்ய முயற்சித்தோம் ஆனால் தொடர்பு கொள்ள முடியவில்லை. மீண்டும் டெலிவரி செய்யலாமா? இன்று முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) விருப்பமான நாள் மற்றும் நேரம் (காலை, மதியம், அல்லது மாலை) தெரிவிக்கவும்.",
    },
    "greeting_address_issue": {
        "en": "Hi, our courier had trouble locating the address for your {brand} order ({awb}). Please share your house/flat number, a nearby landmark, and the 6-digit pincode.",
        "hi": "नमस्ते, आपके {brand} ऑर्डर ({awb}) का पता ढूंढने में डिलीवरी पार्टनर को दिक्कत आई। कृपया अपना मकान/फ्लैट नंबर, नजदीकी लैंडमार्क और 6 अंकों का पिनकोड भेजें।",
        "hinglish": "Namaste, aapke {brand} order ({awb}) ka address dhoondhne mein problem aayi. Please house/flat number, nearby landmark aur 6-digit pincode share karein.",
        "ta": "வணக்கம், உங்கள் {brand} ஆர்டர் ({awb}) முகவரியை கண்டறிய முடியவில்லை. உங்கள் வீட்டு/ஃப்ளாட் எண், அருகிலுள்ள அடையாளம் (landmark), மற்றும் 6 இலக்க பின்கோடை அனுப்பவும்.",
    },
    "greeting_future_delivery": {
        "en": "Hi, we noted that you asked to deliver your {brand} order ({awb}) later. Please share a preferred date (today to 3 days ahead, no Sundays) and slot (morning, afternoon, or evening).",
        "hi": "नमस्ते, आपने अपने {brand} ऑर्डर ({awb}) की डिलीवरी बाद में करने को कहा था। कृपया आज से 3 दिनों के भीतर (रविवार छोड़कर) दिन और समय (सुबह, दोपहर, या शाम) बताएं।",
        "hinglish": "Namaste, aapne apna {brand} order ({awb}) baad mein deliver karne ko kaha tha. Please aaj se 3 din ke andar (Sunday chhodkar) din aur slot (subah, dopahar, ya shaam) batayein.",
        "ta": "வணக்கம், உங்கள் {brand} ஆர்டரை ({awb}) பின்னர் டெலிவரி செய்யக் கேட்டிருந்தீர்கள். இன்று முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) விருப்பமான நாள் மற்றும் நேரம் (காலை, மதியம், அல்லது மாலை) தெரிவிக்கவும்.",
    },
    "greeting_cod_not_ready": {
        "en": "Hi, cash was not ready for your {brand} order ({awb}). Would you like to pay online via a prepaid payment link, or schedule another delivery attempt?",
        "hi": "नमस्ते, आपके {brand} ऑर्डर ({awb}) के लिए नकद उपलब्ध नहीं था। क्या आप ऑनलाइन प्रीपेड पेमेंट लिंक से भुगतान करना चाहेंगे, या दोबारा डिलीवरी का समय तय करें?",
        "hinglish": "Namaste, aapke {brand} order ({awb}) ke liye cash ready nahi tha. Kya aap online prepaid payment link se pay karna chahenge, ya dobara delivery schedule karein?",
        "ta": "வணக்கம், உங்கள் {brand} ஆர்டருக்கு ({awb}) பணம் தயாராக இல்லை. ஆன்லைன் ப்ரீபெய்ட் பேமெண்ட் லிங்க் மூலம் செலுத்த விரும்புகிறீர்களா, அல்லது மீண்டும் டெலிவரி தேதி தேர்வு செய்யலாமா?",
    },
    "greeting_customer_refused": {
        "en": "Hi, our courier noted that your {brand} order ({awb}) was refused. Would you like us to try delivering it again, or would you like to confirm returning the order?",
        "hi": "नमस्ते, हमारे डिलीवरी पार्टनर के अनुसार आपने {brand} ऑर्डर ({awb}) लेने से मना किया था। क्या आप दोबारा डिलीवरी चाहेंगे, या इसे वापस (रिटर्न) करने की पुष्टि करना चाहते हैं?",
        "hinglish": "Namaste, courier ke according aapka {brand} order ({awb}) refuse hua tha. Kya aap dobara delivery chahoge, ya return confirm karna chahte ho?",
        "ta": "வணக்கம், உங்கள் {brand} ஆர்டர் ({awb}) மறுக்கப்பட்டதாக பதிவு செய்யப்பட்டுள்ளது. மீண்டும் டெலிவரி செய்ய வேண்டுமா, அல்லது ஆர்டரை திருப்பி அனுப்ப (return) உறுதி செய்கிறீர்களா?",
    },
    "reminder": {
        "en": "Friendly reminder regarding your {brand} order ({awb}). Please let us know if you'd like to reschedule, update your address, or switch to online payment. If we don't hear back, our team will take this over.",
        "hi": "आपके {brand} ऑर्डर ({awb}) के बारे में एक अनुस्मारक। कृपया बताएं कि क्या आप दोबारा डिलीवरी, पता अपडेट, या ऑनलाइन भुगतान चाहते हैं। जवाब न मिलने पर हमारी टीम इसे आगे संभालेगी।",
        "hinglish": "Aapke {brand} order ({awb}) ke liye ek chhota reminder. Please batayein agar aap reschedule, address update, ya online pay karna chahte hain. Reply na milne par hamari team dekh legi.",
        "ta": "உங்கள் {brand} ஆர்டர் ({awb}) குறித்த நினைவூட்டல். மீண்டும் டெலிவரி, முகவரி மாற்றம், அல்லது ஆன்லைன் பேமெண்ட் வேண்டுமா என தெரிவிக்கவும். பதில் இல்லை எனில் எங்கள் குழு இதைத் தொடரும்.",
    },
    "ask_slot": {
        "en": "Sure! Please share a preferred day (today to 3 days ahead, excluding Sundays; valid dates: {valid_dates}) and a slot (morning, afternoon, or evening).",
        "hi": "जी बिल्कुल! कृपया आज से 3 दिनों के भीतर (रविवार छोड़कर; उपलब्ध तारीखें: {valid_dates}) पसंदीदा दिन और समय (सुबह, दोपहर, या शाम) बताएं।",
        "hinglish": "Sure! Please aaj se 3 din ke andar (Sunday chhodkar; valid dates: {valid_dates}) din aur slot (subah, dopahar, ya shaam) batayein.",
        "ta": "சரி! இன்று முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர; கிடைக்கும் தேதிகள்: {valid_dates}) விருப்பமான நாள் மற்றும் நேரம் (காலை, மதியம், அல்லது மாலை) தெரிவிக்கவும்.",
    },
    "sunday_rejected": {
        "en": "Sorry, we don't deliver on Sundays ({bad_date}). Please pick another date from: {valid_dates}, along with morning, afternoon, or evening.",
        "hi": "माफ़ कीजिए, रविवार ({bad_date}) को डिलीवरी नहीं होती है। कृपया इनमें से कोई और तारीख चुनें: {valid_dates} (सुबह, दोपहर, या शाम)।",
        "hinglish": "Sorry, Sunday ({bad_date}) ko delivery nahi hoti. Please inmein se koi aur date choose karein: {valid_dates} (subah, dopahar, ya shaam).",
        "ta": "மன்னிக்கவும், ஞாயிற்றுக்கிழமை ({bad_date}) டெலிவரி இல்லை. இவற்றில் வேறு தேதியைத் தேர்ந்தெடுக்கவும்: {valid_dates} (காலை, மதியம், அல்லது மாலை).",
    },
    "date_out_of_range": {
        "en": "We can only re-attempt delivery from today up to 3 days ahead (no Sundays). Please choose from: {valid_dates}.",
        "hi": "हम केवल आज से 3 दिनों के भीतर (रविवार छोड़कर) ही दोबारा डिलीवरी शेड्यूल कर सकते हैं। कृपया इनमें से तारीख चुनें: {valid_dates}।",
        "hinglish": "Hum sirf aaj se 3 din ke andar (Sunday chhodkar) hi re-attempt schedule kar sakte hain. Please choose karein: {valid_dates}.",
        "ta": "இன்று முதல் 3 நாட்களுக்குள் மட்டுமே (ஞாயிறு தவிர) மீண்டும் டெலிவரி அமைக்க முடியும். இதில் தேர்ந்தெடுக்கவும்: {valid_dates}.",
    },
    "ask_address": {
        "en": "Please share the complete address including house/flat number, a landmark, and the 6-digit pincode.",
        "hi": "कृपया मकान/फ्लैट नंबर, एक लैंडमार्क और 6 अंकों का पिनकोड सहित पूरा पता भेजें।",
        "hinglish": "Please house/flat number, landmark aur 6-digit pincode ke saath poora address share karein.",
        "ta": "தயவுசெய்து வீட்டு/ஃப்ளாட் எண், அடையாளம் (landmark) மற்றும் 6 இலக்க பின்கோடுடன் முழு முகவரியை அனுப்பவும்.",
    },
    "pincode_rejected": {
        "en": "Sorry, pincode {pincode} is invalid or currently unserviceable. Please share a valid 6-digit serviceable pincode.",
        "hi": "माफ़ कीजिए, पिनकोड {pincode} गलत है या अभी इस क्षेत्र में सेवा उपलब्ध नहीं है। कृपया सही 6 अंकों का पिनकोड भेजें।",
        "hinglish": "Sorry, pincode {pincode} invalid hai ya yahan serviceable nahi hai. Please sahi 6-digit pincode batayein.",
        "ta": "மன்னிக்கவும், பின்கோடு {pincode} தவறானது அல்லது சேவைக்கு உட்படாதது. சரியான 6 இலக்க பின்கோடை அனுப்பவும்.",
    },
    "confirm_reattempt": {
        "en": "Please confirm: schedule a re-attempt for {awb} on {date} ({slot})?",
        "hi": "कृपया पुष्टि करें: क्या {awb} की दोबारा डिलीवरी {date} ({slot}) को शेड्यूल की जाए?",
        "hinglish": "Please confirm karein: kya {awb} ka re-attempt {date} ({slot}) ko schedule kar dein?",
        "ta": "தயவுசெய்து உறுதிப்படுத்தவும்: {awb} ஆர்டருக்கு {date} ({slot}) அன்று மீண்டும் டெலிவரி அமைக்கலாமா?",
    },
    "confirm_address": {
        "en": "Please confirm this updated address for {awb}: {line1}, Landmark: {landmark}, {city}, Pincode: {pincode}. Is this correct?",
        "hi": "कृपया {awb} के लिए यह अपडेट किया गया पता जांचें और पुष्टि करें: {line1}, लैंडमार्क: {landmark}, {city}, पिनकोड: {pincode}। क्या यह सही है?",
        "hinglish": "Please {awb} ke liye yeh updated address confirm karein: {line1}, Landmark: {landmark}, {city}, Pincode: {pincode}. Kya yeh sahi hai?",
        "ta": "{awb} ஆர்டருக்கான இந்த புதுப்பிக்கப்பட்ட முகவரியை உறுதிப்படுத்தவும்: {line1}, அடையாளம்: {landmark}, {city}, பின்கோடு: {pincode}. இது சரியா?",
    },
    "confirm_prepaid": {
        "en": "Please confirm: switch {awb} from Cash on Delivery to Prepaid so our system can send you an online payment link?",
        "hi": "कृपया पुष्टि करें: क्या {awb} को कैश ऑन डिलीवरी से प्रीपेड में बदल दें ताकि ऑनलाइन पेमेंट लिंक भेजा जा सके?",
        "hinglish": "Please confirm karein: kya {awb} ko COD se prepaid switch kar dein taaki payment link bheja ja sake?",
        "ta": "உறுதிப்படுத்தவும்: ஆன்லைன் பேமெண்ட் லிங்க் அனுப்ப {awb} ஆர்டரை COD-இலிருந்து ப்ரீபெய்டுக்கு மாற்றலாமா?",
    },
    "ask_refusal_confirm": {
        "en": "Understood. Just to be sure, would you like us to return (RTO) your order {awb}, or would you prefer another delivery attempt?",
        "hi": "समझ गए। कृपया पुष्टि करें — क्या आप वाकई अपना ऑर्डर {awb} वापस (रिटर्न/RTO) करवाना चाहते हैं, या दोबारा डिलीवरी चाहते हैं?",
        "hinglish": "Samajh gaya. Confirm karne ke liye — kya aap sach mein order {awb} return (RTO) karwana chahte hain, ya dobara delivery attempt chahiye?",
        "ta": "புரிந்தது. உறுதியாக {awb} ஆர்டரை திருப்பி அனுப்ப (RTO) விரும்புகிறீர்களா, அல்லது மீண்டும் டெலிவரி முயற்சி செய்யலாமா?",
    },
    "confirm_rto": {
        "en": "Please confirm: cancel delivery and mark order {awb} for Return to Origin (RTO)?",
        "hi": "कृपया पुष्टि करें: क्या ऑर्डर {awb} की डिलीवरी रद्द करके इसे वापस (RTO) भेज दिया जाए?",
        "hinglish": "Please confirm karein: kya order {awb} cancel karke Return to Origin (RTO) mark kar dein?",
        "ta": "தயவுசெய்து உறுதிப்படுத்தவும்: {awb} ஆர்டரை ரத்து செய்து திருப்பி அனுப்ப (RTO) குறிக்கலாமா?",
    },
    "confirmed_reattempt": {
        "en": "Confirmed! Your re-attempt for {awb} has been registered for {date} ({slot}).",
        "hi": "पुष्टि हो गई! आपके ऑर्डर {awb} की दोबारा डिलीवरी {date} ({slot}) के लिए दर्ज कर दी गई है।",
        "hinglish": "Confirmed! Aapke order {awb} ka re-attempt {date} ({slot}) ke liye register ho gaya hai.",
        "ta": "உறுதி செய்யப்பட்டது! {awb} ஆர்டருக்கான மறு டெலிவரி {date} ({slot}) அன்று பதிவு செய்யப்பட்டது.",
    },
    "confirmed_address": {
        "en": "Confirmed! Your updated address for {awb} (pincode {pincode}) has been saved in our delivery system.",
        "hi": "पुष्टि हो गई! आपके ऑर्डर {awb} का अपडेट किया गया पता (पिनकोड {pincode}) दर्ज कर दिया गया है।",
        "hinglish": "Confirmed! Aapke order {awb} ka updated address (pincode {pincode}) system mein save ho gaya hai.",
        "ta": "உறுதி செய்யப்பட்டது! {awb} ஆர்டருக்கான புதுப்பிக்கப்பட்ட முகவரி (பின்கோடு {pincode}) சேமிக்கப்பட்டது.",
    },
    "confirmed_prepaid": {
        "en": "Confirmed! Your order {awb} has been switched to prepaid. Our system will send you the payment link shortly.",
        "hi": "पुष्टि हो गई! आपका ऑर्डर {awb} प्रीपेड में बदल दिया गया है। पेमेंट लिंक शीघ्र ही भेज दिया जाएगा।",
        "hinglish": "Confirmed! Aapka order {awb} prepaid mein switch ho gaya hai. Payment link jaldi hi bhej diya jayega.",
        "ta": "உறுதி செய்யப்பட்டது! {awb} ஆர்டர் ப்ரீபெய்டுக்கு மாற்றப்பட்டது. பேமெண்ட் லிங்க் விரைவில் அனுப்பப்படும்.",
    },
    "confirmed_rto": {
        "en": "Confirmed! Your order {awb} has been marked for Return to Origin (RTO).",
        "hi": "पुष्टि हो गई! आपका ऑर्डर {awb} वापस भेजने (RTO) के लिए दर्ज कर दिया गया है।",
        "hinglish": "Confirmed! Aapka order {awb} Return to Origin (RTO) ke liye mark ho gaya hai.",
        "ta": "உறுதி செய்யப்பட்டது! {awb} ஆர்டர் திருப்பி அனுப்ப (RTO) குறிக்கப்பட்டுள்ளது.",
    },
    "write_failed": {
        "en": "Sorry, we could not confirm this update in our delivery system right now. We have not marked it complete — our operations team will follow up to assist you.",
        "hi": "माफ़ कीजिए, अभी हम इस अपडेट की पुष्टि अपने डिलीवरी सिस्टम में नहीं कर पाए। इसे पूरा दर्ज नहीं किया गया है — हमारी टीम आपकी मदद के लिए संपर्क करेगी।",
        "hinglish": "Sorry, abhi yeh update delivery system mein confirm nahi ho paya. Humne ise complete mark nahi kiya hai — hamari ops team follow up karegi.",
        "ta": "மன்னிக்கவும், இந்த மாற்றத்தை இப்போது டெலிவரி சிஸ்டத்தில் உறுதி செய்ய முடியவில்லை. எங்கள் செயல்பாட்டுக் குழு உங்களைத் தொடர்பு கொள்ளும்.",
    },
    "opt_out_confirmed": {
        "en": "You have been opted out of messages for order {awb}. We will not message you again.",
        "hi": "आपने ऑर्डर {awb} के लिए संदेश बंद (opt-out) कर दिए हैं। अब आपको कोई संदेश नहीं भेजा जाएगा।",
        "hinglish": "Aapne order {awb} ke liye messages band (opt-out) kar diye hain. Ab koi message nahi bheja jayega.",
        "ta": "{awb} ஆர்டருக்கான செய்திகளிலிருந்து நீங்கள் நீக்கப்பட்டுள்ளீர்கள். இனி செய்திகள் அனுப்பப்படமாட்டாது.",
    },
    "opt_out_local_only": {
        "en": "We have stopped messages from our side for order {awb} and will not message you again. Our team will also sync this preference with the courier system.",
        "hi": "हमने अपनी ओर से ऑर्डर {awb} के लिए संदेश बंद कर दिए हैं। हमारी टीम इसे कूरियर सिस्टम में भी अपडेट करेगी।",
        "hinglish": "Humne apni side se order {awb} ke messages band kar diye hain aur ab message nahi bhejenge. Hamari team ise courier system mein bhi update karegi.",
        "ta": "{awb} ஆர்டருக்கான செய்திகளை எங்கள் தரப்பிலிருந்து நிறுத்திவிட்டோம். எங்கள் குழு இதைக் கூரியர் சிஸ்டத்திலும் புதுப்பிக்கும்.",
    },
    "close_politely": {
        "en": "Sorry for the inconvenience. We will end this chat here. If you still need help with order {awb}, you may contact our operations support desk directly.",
        "hi": "असुविधा के लिए खेद है। हम यह बातचीत यहीं समाप्त कर रहे हैं। ऑर्डर {awb} के लिए सहायता चाहिए तो कृपया हमारी सहायता टीम से सीधे संपर्क करें।",
        "hinglish": "Asawidha ke liye sorry. Hum yeh chat yahin end kar rahe hain. Agar order {awb} ke liye help chahiye to ops support se contact kar sakte hain.",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இந்த உரையாடலை இங்கே முடிக்கிறோம். {awb} ஆர்டர் உதவிக்கு எங்கள் ஆதரவு குழுவைத் தொடர்பு கொள்ளலாம்.",
    },
    "no_promise": {
        "en": "I'm sorry, I cannot offer any refund, discount, or free delivery. However, I can arrange another delivery attempt, switch to online payment, or mark the order for return. What would you prefer?",
        "hi": "माफ़ कीजिए, मैं कोई रिफंड, छूट (डिस्काउंट) या फ्री डिलीवरी का वादा नहीं कर सकता। हालांकि मैं दोबारा डिलीवरी, ऑनलाइन भुगतान, या रिटर्न की व्यवस्था कर सकता हूँ। आप क्या चाहेंगे?",
        "hinglish": "Sorry, main koi refund, discount ya free delivery promise nahi kar sakta. Main aapke liye re-attempt, online payment ya return arrange kar sakta hoon. Aap kya chahenge?",
        "ta": "மன்னிக்கவும், என்னால் தள்ளுபடி, பணம் திரும்பப் பெறுதல் (refund) அல்லது இலவச டெலிவரி வழங்க முடியாது. ஆனால் மீண்டும் டெலிவரி, ஆன்லைன் பேமெண்ட், அல்லது ஆர்டர் ரிட்டர்ன் ஏற்பாடு செய்யலாம். எதை விரும்புகிறீர்கள்?",
    },
    "redirect": {
        "en": "I can only help with delivering your {brand} order ({awb}). Would you like to schedule a re-attempt, update your address, pay online, or return the order?",
        "hi": "मैं केवल आपके {brand} ऑर्डर ({awb}) की डिलीवरी में मदद कर सकता हूँ। क्या आप दोबारा डिलीवरी, पता अपडेट, ऑनलाइन भुगतान या रिटर्न चाहते हैं?",
        "hinglish": "Main sirf aapke {brand} order ({awb}) ki delivery mein help kar sakta hoon. Kya aap re-attempt, address update, online payment ya return chahte hain?",
        "ta": "உங்கள் {brand} ஆர்டர் ({awb}) டெலிவரிக்கு மட்டுமே என்னால் உதவ முடியும். மீண்டும் டெலிவரி, முகவரி மாற்றம், ஆன்லைன் பேமெண்ட், அல்லது ரிட்டர்ன் வேண்டுமா?",
    },
    "ask_clarify": {
        "en": "Could you please confirm whether you would like to reschedule delivery, update the address, pay online, or return order {awb}?",
        "hi": "कृपया बताएं कि क्या आप ऑर्डर {awb} की डिलीवरी दोबारा शेड्यूल करना, पता अपडेट करना, ऑनलाइन भुगतान करना, या इसे वापस करना चाहते हैं?",
        "hinglish": "Please confirm karein ki aap order {awb} reschedule, address update, online pay, ya return karwana chahte hain?",
        "ta": "{awb} ஆர்டருக்கு மீண்டும் டெலிவரி, முகவரி மாற்றம், ஆன்லைன் பேமெண்ட், அல்லது ரிட்டர்ன் வேண்டுமா என தெரிவிக்கவும்?",
    },
    "cancelled_pending": {
        "en": "Okay, I have not made any change to order {awb}. How would you like to proceed — reschedule, update address, pay online, or return?",
        "hi": "ठीक है, ऑर्डर {awb} में कोई बदलाव नहीं किया गया है। आप आगे क्या चाहते हैं — दोबारा डिलीवरी, पता अपडेट, ऑनलाइन भुगतान, या रिटर्न?",
        "hinglish": "Theek hai, order {awb} mein koi change nahi kiya gaya. Aap aage kya chahte hain — reschedule, address update, online pay, ya return?",
        "ta": "சரி, {awb} ஆர்டரில் எந்த மாற்றமும் செய்யப்படவில்லை. அடுத்து என்ன செய்ய விரும்புகிறீர்கள் — மறு டெலிவரி, முகவரி மாற்றம், ஆன்லைன் பேமெண்ட், அல்லது ரிட்டர்ன்?",
    },
}


def render_template(key: str, language: str, **kwargs: object) -> str:
    lang = normalize_language(language)
    bucket = _MESSAGES[key]
    tmpl = bucket.get(lang) or bucket["en"]
    return tmpl.format(**kwargs)
