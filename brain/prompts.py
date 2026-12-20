"""All scripted lines. Code fills the blanks; the LLM never writes these (hard rule 1).

Full call-flow lines exist for English, Hindi (Roman letters) and Tamil. Other languages are understood
(STT + keywords) but answered in English until their lines are added: add a block to FLOW and, for dates,
a month list to MONTHS. Tamil and Hindi lines were written by Claude and need native review.
"""

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

from .languages import DEFAULT_LANGUAGE, LANGUAGES, greeting_language_list
from .numbers import format_indian, spell_out

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "customers.json"

REASON_KEYS = ("file_claim", "claim_status", "policy_question", "general_question", "complaint", "other")


@lru_cache(maxsize=1)
def company_name() -> str:
    """Company name comes only from customers.json -> company.display_name (CLAUDE.md 4b)."""
    with open(DATA_FILE, encoding="utf-8") as f:
        return json.load(f)["company"]["display_name"]


def spoken_company_name() -> str:
    # Brackets are not spoken well by TTS: "XYZ Health Insurance (Demo)" -> "XYZ Health Insurance Demo".
    return company_name().replace("(", "").replace(")", "")


FLOW: dict[str, dict[str, str]] = {
    "en": {
        "reason_file_claim": "Sure, I will help you file a claim.",
        "reason_claim_status": "Sure, I will help you check your claim status.",
        "reason_policy_question": "Sure, I will help you with your policy question.",
        "reason_general_question": "Sure, please go ahead and ask your question.",
        "reason_complaint": "I am sorry to hear that. I will help you register your complaint.",
        "reason_other": "Sure, I will arrange a callback for you.",
        "switched": "Sure, I will continue in English.",
        "lang_unavailable": "Sorry, for now I can speak English, Hindi and Tamil fully. I will continue in English.",
        "how_help": "How can I help you?",
        "again": "Sorry, I did not catch that.",
        "reprompt_reason": "Would you like to file a claim, check a claim status, or ask a question?",
        "callback_arranged": "I will arrange a callback for you. Our team will contact you soon.",
        "anything_else": "Is there anything else I can help you with?",
        "what_else": "Sure, what else can I help you with?",
        "goodbye": "Thank you for calling {company}. Goodbye!",
        "ok": "Okay.",
        "yes_no_again": "Please say yes or no.",
        "ask_policy": "May I have your policy number? It starts with H P, followed by 8 digits.",
        "ask_policy_ex": "Please say your policy number slowly, one digit at a time. For example, H P 1 0 0 2 3 4 5 6.",
        "policy_not_found": "I could not find policy {pn}. Please say your policy number again.",
        "ask_dob": "I heard {pn}. Thank you. Now please tell me the policyholder's date of birth.",
        "ask_dob_ex": "Please say the date of birth with day, month and year. For example, 5 March 1985.",
        "dob_mismatch": "That does not match our records. Please tell me the policyholder's date of birth again.",
        "verified": "Thank you, {name}.",
        "ask_member": "Who was treated? You can say self, or the name or relation of the family member. Members on the policy are {members}.",
        "ask_incident": "Please tell me briefly what happened, and on which date the patient was admitted.",
        "ask_incident_date": "On which date was the patient admitted? For example, 28 November 2026.",
        "ask_incident_desc": "Please tell me briefly what happened, or what the illness was.",
        "date_future": "That date is in the future. Please tell me the admission date again.",
        "date_outside": "That date is outside your policy period, which runs from {start} to {end}. Please tell me the date again.",
        "ask_hospital": "Which hospital was the patient admitted to, and in which city?",
        "ask_hospital_city": "In which city is {hospital}?",
        "ask_bill": "What is the total bill amount in rupees?",
        "ask_bill_ex": "Please say the amount in rupees, for example 45000, or one lakh fifty thousand.",
        "bill_low": "I heard {amount} rupees, which looks too low. Please say the bill amount again.",
        "bill_high": "I heard {amount} rupees, which is more than your sum insured. Please say the bill amount again.",
        "ask_more_bills": "I noted {amount} rupees. Is there any other bill, for example pharmacy bills?",
        "ask_next_bill": "Please tell me the amount of the next bill.",
        "ask_documents": "Which documents do you have? For example discharge summary, final hospital bill, pharmacy bills, test reports, photo ID and bank details. You can also say all.",
        "readback": "Let me read back your claim. Patient: {member}. Hospital: {hospital}, {city}. What happened: {incident}. Admission date: {date}. Total bill: {amount} rupees. {docs_line} Is everything correct? Please say yes or no.",
        "docs_pending": "Documents still pending: {docs}.",
        "docs_complete": "You have all the documents.",
        "ask_confirm": "Please say yes if the details are correct, or no if something is wrong.",
        "ask_correction": "Which detail is wrong? You can say the patient, hospital, date, what happened, bill amount, or documents.",
        "filing": "Thank you. I am filing your claim now.",
        "claim_filed": "Your claim has been filed. Your claim ID is {claim_id}. I have also sent the details by SMS. {pending_note} The final decision is made when the claim is assessed.",
        "pending_note": "Please upload the pending documents within 30 days of discharge: {docs}.",
        "filing_failed": "Sorry, I could not file the claim right now. I will arrange a callback for you.",
        "status_none": "I could not find any claims on this policy.",
        "status_line": "Claim {claim_id} for {member}: {status_text}",
        "st_submitted": "The claim is registered.",
        "st_documents_pending": "Some documents are still needed: {docs}.",
        "st_query_raised": "We need more information. {query}",
        "st_under_review": "All documents are received and the claim is being assessed.",
        "st_settled": "The claim is settled. {settled} rupees were paid against {claimed} rupees claimed.",
        "st_closed": "The claim is closed.",
        "ask_policy_question": "What would you like to know about your policy?",
        "fact_sum_insured": "Your sum insured is {amount} rupees.",
        "fact_validity": "Your policy runs from {start} to {end}.",
        "fact_status": "Your policy is {status}.",
        "fact_members": "The members on your policy are {members}.",
        "ask_complaint": "Please tell me your complaint briefly.",
        "complaint_registered": "I have registered your complaint. Our team will get back to you, and we aim to resolve complaints within 14 days.",
        "offer_callback": "I do not have that information. Shall I arrange a callback for you?",
        "ask_network": "Please tell me the hospital name and city.",
        "network_yes": "{hospital}, {city}, is in our network, so cashless treatment is available there.",
        "network_no": "{hospital}, {city}, is not in our network, so you would pay first and claim by reimbursement.",
        "network_unknown": "I could not find that hospital in our network list.",
        "expired": "Your policy ended on {end}. I cannot file a new claim on an expired policy. You can renew it, and I will arrange a callback to help you.",
        "and": "and",
    },
    "hi": {
        "reason_file_claim": "Theek hai, main aapki claim file karne mein madad karungi.",
        "reason_claim_status": "Theek hai, main aapki claim ka status check karne mein madad karungi.",
        "reason_policy_question": "Theek hai, main aapki policy ke baare mein madad karungi.",
        "reason_general_question": "Theek hai, aap apna sawaal poochhiye.",
        "reason_complaint": "Mujhe khed hai. Main aapki shikayat darj karne mein madad karungi.",
        "reason_other": "Theek hai, main aapke liye callback ki vyavastha karungi.",
        "switched": "Theek hai, ab main Hindi mein baat karungi.",
        "how_help": "Main aapki kya madad kar sakti hoon?",
        "again": "Maaf kijiye, main samajh nahi paayi.",
        "reprompt_reason": "Kya aap claim file karna chahte hain, claim ka status jaanna chahte hain, ya koi sawaal poochhna chahte hain?",
        "callback_arranged": "Main aapke liye callback ki vyavastha karti hoon. Hamari team aapse jald sampark karegi.",
        "anything_else": "Kya main aapki aur koi madad kar sakti hoon?",
        "what_else": "Zaroor, main aur kya madad kar sakti hoon?",
        "goodbye": "{company} mein call karne ke liye dhanyavaad. Namaste!",
        "ok": "Theek hai.",
        "yes_no_again": "Kripya haan ya nahi boliye.",
        "ask_policy": "Kripya apna policy number batayein. Yeh H P se shuru hota hai, phir 8 ank.",
        "ask_policy_ex": "Kripya policy number dheere dheere, ek ek ank karke boliye. Jaise H P 1 0 0 2 3 4 5 6.",
        "policy_not_found": "Mujhe policy {pn} nahi mili. Kripya policy number dobara boliye.",
        "ask_dob": "Maine suna {pn}. Dhanyavaad. Ab kripya policy holder ki janam tithi batayein.",
        "ask_dob_ex": "Kripya janam tithi din, mahina aur saal ke saath boliye. Jaise 5 March 1985.",
        "dob_mismatch": "Yeh hamare record se match nahi karta. Kripya policy holder ki janam tithi dobara boliye.",
        "verified": "Dhanyavaad, {name}.",
        "ask_member": "Ilaaj kiska hua tha? Aap self, ya parivaar ke sadasya ka naam ya rishta bol sakte hain. Policy mein shaamil hain: {members}.",
        "ask_incident": "Kripya sankshep mein batayein kya hua, aur marij kis tarikh ko bharti hua.",
        "ask_incident_date": "Marij kis tarikh ko bharti hua? Jaise 28 November 2026.",
        "ask_incident_desc": "Kripya sankshep mein batayein kya hua ya bimari kya thi.",
        "date_future": "Yeh tarikh aane wale samay ki hai. Kripya bharti ki tarikh dobara batayein.",
        "date_outside": "Yeh tarikh aapki policy avadhi ke bahar hai, jo {start} se {end} tak hai. Kripya tarikh dobara batayein.",
        "ask_hospital": "Marij kis hospital mein bharti hua, aur kis shehar mein?",
        "ask_hospital_city": "{hospital} kis shehar mein hai?",
        "ask_bill": "Kul bill ki raashi rupaye mein kitni hai?",
        "ask_bill_ex": "Kripya raashi rupaye mein boliye, jaise 45000, ya ek lakh pachaas hazaar.",
        "bill_low": "Maine {amount} rupaye suna, jo bahut kam lagta hai. Kripya bill ki raashi dobara boliye.",
        "bill_high": "Maine {amount} rupaye suna, jo aapke sum insured se zyada hai. Kripya bill ki raashi dobara boliye.",
        "ask_more_bills": "Maine {amount} rupaye note kiye. Kya koi aur bill hai, jaise dawaiyon ka bill?",
        "ask_next_bill": "Kripya agle bill ki raashi batayein.",
        "ask_documents": "Aapke paas kaun se documents hain? Jaise discharge summary, final hospital bill, dawaiyon ke bill, test reports, photo ID aur bank details. Aap sab bhi bol sakte hain.",
        "readback": "Main aapki claim dohrati hoon. Marij: {member}. Hospital: {hospital}, {city}. Kya hua: {incident}. Bharti ki tarikh: {date}. Kul bill: {amount} rupaye. {docs_line} Kya sab sahi hai? Kripya haan ya nahi boliye.",
        "docs_pending": "Baaki documents: {docs}.",
        "docs_complete": "Aapke paas sabhi documents hain.",
        "ask_confirm": "Agar sab sahi hai to haan boliye, kuch galat hai to nahi boliye.",
        "ask_correction": "Kya galat hai? Aap marij, hospital, tarikh, kya hua, bill ki raashi, ya documents bol sakte hain.",
        "filing": "Dhanyavaad. Main abhi aapki claim file kar rahi hoon.",
        "claim_filed": "Aapki claim file ho gayi hai. Aapka claim ID hai {claim_id}. Maine details SMS se bhi bheji hain. {pending_note} Aakhri faisla claim ki jaanch ke samay hota hai.",
        "pending_note": "Baaki documents discharge ke 30 din ke andar upload karein: {docs}.",
        "filing_failed": "Maaf kijiye, abhi claim file nahi ho paayi. Main callback ki vyavastha karti hoon.",
        "status_none": "Mujhe is policy par koi claim nahi mila.",
        "status_line": "Claim {claim_id}, {member} ke liye: {status_text}",
        "st_submitted": "Claim register ho gayi hai.",
        "st_documents_pending": "Kuch documents abhi chahiye: {docs}.",
        "st_query_raised": "Humein aur jaankari chahiye. {query}",
        "st_under_review": "Sabhi documents mil gaye hain aur claim ki jaanch ho rahi hai.",
        "st_settled": "Claim settle ho gayi hai. {claimed} rupaye ke claim mein se {settled} rupaye ka payment hua.",
        "st_closed": "Claim band ho gayi hai.",
        "ask_policy_question": "Aap apni policy ke baare mein kya jaanna chahte hain?",
        "fact_sum_insured": "Aapka sum insured {amount} rupaye hai.",
        "fact_validity": "Aapki policy {start} se {end} tak hai.",
        "fact_status": "Aapki policy abhi {status} hai.",
        "fact_members": "Policy mein shaamil sadasya hain: {members}.",
        "ask_complaint": "Kripya apni shikayat sankshep mein batayein.",
        "complaint_registered": "Maine aapki shikayat darj kar li hai. Hamari team aapse sampark karegi, aur hum 14 din mein shikayat suljhane ki koshish karte hain.",
        "offer_callback": "Mere paas yeh jaankari nahi hai. Kya main aapke liye callback ki vyavastha karoon?",
        "ask_network": "Kripya hospital ka naam aur shehar batayein.",
        "network_yes": "{hospital}, {city}, hamare network mein hai, isliye wahan cashless ilaaj mil sakta hai.",
        "network_no": "{hospital}, {city}, hamare network mein nahi hai, isliye aap pehle payment karenge aur reimbursement se claim karenge.",
        "network_unknown": "Mujhe yeh hospital hamari network list mein nahi mila.",
        "expired": "Aapki policy {end} ko khatam ho gayi. Expired policy par main nayi claim file nahi kar sakti. Aap policy renew kar sakte hain, aur main callback ki vyavastha karti hoon.",
        "and": "aur",
    },
    "ta": {
        "reason_file_claim": "சரி, கிளைம் பதிவு செய்ய நான் உதவுகிறேன்.",
        "reason_claim_status": "சரி, உங்கள் கிளைம் நிலையை சரிபார்க்க நான் உதவுகிறேன்.",
        "reason_policy_question": "சரி, உங்கள் பாலிசி பற்றிய கேள்விக்கு நான் உதவுகிறேன்.",
        "reason_general_question": "சரி, உங்கள் கேள்வியைக் கேளுங்கள்.",
        "reason_complaint": "மன்னிக்கவும். உங்கள் புகாரைப் பதிவு செய்ய நான் உதவுகிறேன்.",
        "reason_other": "சரி, உங்களுக்காக திரும்ப அழைப்பிற்கு ஏற்பாடு செய்கிறேன்.",
        "switched": "சரி, இனி தமிழில் பேசுகிறேன்.",
        "how_help": "உங்களுக்கு நான் எப்படி உதவ முடியும்?",
        "again": "மன்னிக்கவும், எனக்குப் புரியவில்லை.",
        "reprompt_reason": "கிளைம் பதிவு செய்ய வேண்டுமா, கிளைம் நிலையை அறிய வேண்டுமா, அல்லது ஏதாவது கேள்வி கேட்க வேண்டுமா?",
        "callback_arranged": "உங்களுக்காக திரும்ப அழைப்பிற்கு ஏற்பாடு செய்கிறேன். எங்கள் குழு விரைவில் உங்களைத் தொடர்பு கொள்ளும்.",
        "anything_else": "வேறு ஏதாவது உதவி வேண்டுமா?",
        "what_else": "சரி, வேறு என்ன உதவி வேண்டும்?",
        "goodbye": "{company} நிறுவனத்தை அழைத்ததற்கு நன்றி. வணக்கம்!",
        "ok": "சரி.",
        "yes_no_again": "தயவுசெய்து ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.",
        "ask_policy": "உங்கள் பாலிசி எண்ணைச் சொல்லுங்கள். அது H P என்று தொடங்கி 8 இலக்கங்கள் இருக்கும்.",
        "ask_policy_ex": "பாலிசி எண்ணை மெதுவாக, ஒவ்வொரு இலக்கமாகச் சொல்லுங்கள். உதாரணம்: H P 1 0 0 2 3 4 5 6.",
        "policy_not_found": "பாலிசி {pn} எனக்குக் கிடைக்கவில்லை. தயவுசெய்து பாலிசி எண்ணை மீண்டும் சொல்லுங்கள்.",
        "ask_dob": "நான் கேட்டது {pn}. நன்றி. இப்போது பாலிசிதாரரின் பிறந்த தேதியைச் சொல்லுங்கள்.",
        "ask_dob_ex": "பிறந்த தேதியை நாள், மாதம், ஆண்டுடன் சொல்லுங்கள். உதாரணம்: 5 மார்ச் 1985.",
        "dob_mismatch": "இது எங்கள் பதிவுகளுடன் பொருந்தவில்லை. பாலிசிதாரரின் பிறந்த தேதியை மீண்டும் சொல்லுங்கள்.",
        "verified": "நன்றி, {name}.",
        "ask_member": "யாருக்கு சிகிச்சை நடந்தது? நீங்களே என்றோ, குடும்ப உறுப்பினரின் பெயர் அல்லது உறவு என்றோ சொல்லலாம். பாலிசியில் உள்ளவர்கள்: {members}.",
        "ask_incident": "என்ன நடந்தது, நோயாளி எந்தத் தேதியில் அனுமதிக்கப்பட்டார் என்பதைச் சுருக்கமாகச் சொல்லுங்கள்.",
        "ask_incident_date": "நோயாளி எந்தத் தேதியில் அனுமதிக்கப்பட்டார்? உதாரணம்: 28 நவம்பர் 2026.",
        "ask_incident_desc": "என்ன நடந்தது அல்லது என்ன நோய் என்பதைச் சுருக்கமாகச் சொல்லுங்கள்.",
        "date_future": "அது எதிர்காலத் தேதி. அனுமதிக்கப்பட்ட தேதியை மீண்டும் சொல்லுங்கள்.",
        "date_outside": "அந்தத் தேதி உங்கள் பாலிசி காலத்துக்கு வெளியே உள்ளது. பாலிசி காலம் {start} முதல் {end} வரை. தேதியை மீண்டும் சொல்லுங்கள்.",
        "ask_hospital": "நோயாளி எந்த மருத்துவமனையில், எந்த நகரத்தில் அனுமதிக்கப்பட்டார்?",
        "ask_hospital_city": "{hospital} எந்த நகரத்தில் உள்ளது?",
        "ask_bill": "மொத்த பில் தொகை எத்தனை ரூபாய்?",
        "ask_bill_ex": "தொகையை ரூபாயில் சொல்லுங்கள். உதாரணம்: 45000, அல்லது 1 லட்சம் 50 ஆயிரம்.",
        "bill_low": "நான் கேட்டது {amount} ரூபாய், இது மிகவும் குறைவாகத் தெரிகிறது. பில் தொகையை மீண்டும் சொல்லுங்கள்.",
        "bill_high": "நான் கேட்டது {amount} ரூபாய், இது உங்கள் காப்பீட்டுத் தொகையை விட அதிகம். பில் தொகையை மீண்டும் சொல்லுங்கள்.",
        "ask_more_bills": "{amount} ரூபாய் குறித்துக் கொண்டேன். வேறு ஏதாவது பில் உள்ளதா, உதாரணமாக மருந்து பில்?",
        "ask_next_bill": "அடுத்த பில்லின் தொகையைச் சொல்லுங்கள்.",
        "ask_documents": "உங்களிடம் என்னென்ன ஆவணங்கள் உள்ளன? உதாரணமாக டிஸ்சார்ஜ் சுருக்கம், இறுதி மருத்துவமனை பில், மருந்து பில்கள், பரிசோதனை அறிக்கைகள், புகைப்பட அடையாள அட்டை, வங்கி விவரங்கள். எல்லாம் என்றும் சொல்லலாம்.",
        "readback": "உங்கள் கிளைம் விவரங்களை மீண்டும் சொல்கிறேன். நோயாளி: {member}. மருத்துவமனை: {hospital}, {city}. என்ன நடந்தது: {incident}. அனுமதித் தேதி: {date}. மொத்த பில்: {amount} ரூபாய். {docs_line} எல்லாம் சரியா? ஆம் அல்லது இல்லை என்று சொல்லுங்கள்.",
        "docs_pending": "மீதமுள்ள ஆவணங்கள்: {docs}.",
        "docs_complete": "உங்களிடம் எல்லா ஆவணங்களும் உள்ளன.",
        "ask_confirm": "எல்லாம் சரியென்றால் ஆம், ஏதாவது தவறென்றால் இல்லை என்று சொல்லுங்கள்.",
        "ask_correction": "எது தவறு? நோயாளி, மருத்துவமனை, தேதி, என்ன நடந்தது, பில் தொகை, அல்லது ஆவணங்கள் என்று சொல்லலாம்.",
        "filing": "நன்றி. இப்போது உங்கள் கிளைமைப் பதிவு செய்கிறேன்.",
        "claim_filed": "உங்கள் கிளைம் பதிவு செய்யப்பட்டது. உங்கள் கிளைம் ஐடி {claim_id}. விவரங்களை SMS-இலும் அனுப்பியுள்ளேன். {pending_note} இறுதி முடிவு கிளைம் மதிப்பிடப்படும் போது எடுக்கப்படும்.",
        "pending_note": "மீதமுள்ள ஆவணங்களை டிஸ்சார்ஜ் ஆன 30 நாட்களுக்குள் பதிவேற்றவும்: {docs}.",
        "filing_failed": "மன்னிக்கவும், இப்போது கிளைம் பதிவு செய்ய முடியவில்லை. திரும்ப அழைப்பிற்கு ஏற்பாடு செய்கிறேன்.",
        "status_none": "இந்தப் பாலிசியில் எந்த கிளைமும் எனக்குக் கிடைக்கவில்லை.",
        "status_line": "கிளைம் {claim_id}, {member} அவர்களுக்காக: {status_text}",
        "st_submitted": "கிளைம் பதிவு செய்யப்பட்டுள்ளது.",
        "st_documents_pending": "சில ஆவணங்கள் இன்னும் தேவை: {docs}.",
        "st_query_raised": "எங்களுக்கு கூடுதல் தகவல் தேவை. {query}",
        "st_under_review": "எல்லா ஆவணங்களும் கிடைத்துவிட்டன, கிளைம் மதிப்பிடப்பட்டு வருகிறது.",
        "st_settled": "கிளைம் தீர்க்கப்பட்டது. {claimed} ரூபாய் கிளைமில் {settled} ரூபாய் வழங்கப்பட்டது.",
        "st_closed": "கிளைம் மூடப்பட்டுள்ளது.",
        "ask_policy_question": "உங்கள் பாலிசி பற்றி என்ன தெரிந்துகொள்ள விரும்புகிறீர்கள்?",
        "fact_sum_insured": "உங்கள் காப்பீட்டுத் தொகை {amount} ரூபாய்.",
        "fact_validity": "உங்கள் பாலிசி {start} முதல் {end} வரை செல்லுபடியாகும்.",
        "fact_status": "உங்கள் பாலிசி தற்போது {status} நிலையில் உள்ளது.",
        "fact_members": "பாலிசியில் உள்ளவர்கள்: {members}.",
        "ask_complaint": "உங்கள் புகாரைச் சுருக்கமாகச் சொல்லுங்கள்.",
        "complaint_registered": "உங்கள் புகாரைப் பதிவு செய்துவிட்டேன். எங்கள் குழு உங்களைத் தொடர்பு கொள்ளும், 14 நாட்களில் தீர்க்க முயற்சிப்போம்.",
        "offer_callback": "என்னிடம் அந்தத் தகவல் இல்லை. உங்களுக்காக திரும்ப அழைப்பிற்கு ஏற்பாடு செய்யட்டுமா?",
        "ask_network": "மருத்துவமனையின் பெயரையும் நகரத்தையும் சொல்லுங்கள்.",
        "network_yes": "{hospital}, {city} எங்கள் நெட்வொர்க்கில் உள்ளது, எனவே அங்கு கேஷ்லெஸ் சிகிச்சை கிடைக்கும்.",
        "network_no": "{hospital}, {city} எங்கள் நெட்வொர்க்கில் இல்லை, எனவே முதலில் நீங்கள் பணம் செலுத்தி, ரீஇம்பர்ஸ்மென்ட் மூலம் கிளைம் செய்ய வேண்டும்.",
        "network_unknown": "அந்த மருத்துவமனை எங்கள் நெட்வொர்க் பட்டியலில் கிடைக்கவில்லை.",
        "expired": "உங்கள் பாலிசி {end} அன்று முடிந்துவிட்டது. காலாவதியான பாலிசியில் புதிய கிளைம் பதிவு செய்ய முடியாது. நீங்கள் பாலிசியைப் புதுப்பிக்கலாம், திரும்ப அழைப்பிற்கு ஏற்பாடு செய்கிறேன்.",
        "and": "மற்றும்",
    },
}

FLOW_LANGUAGES = tuple(FLOW)

MONTHS = {
    "en": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"],
    "ta": ["ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்",
           "நவம்பர்", "டிசம்பர்"],
}
MONTHS["hi"] = MONTHS["en"]

DOCUMENT_NAMES = {
    "en": {
        "discharge_summary": "discharge summary", "final_bill": "final hospital bill",
        "pharmacy_bills": "pharmacy bills with prescriptions", "test_reports": "test reports",
        "photo_id": "photo ID", "bank_details": "bank details",
    },
    "hi": {
        "discharge_summary": "discharge summary", "final_bill": "final hospital bill",
        "pharmacy_bills": "dawaiyon ke bill aur parchi", "test_reports": "test reports",
        "photo_id": "photo ID", "bank_details": "bank details",
    },
    "ta": {
        "discharge_summary": "டிஸ்சார்ஜ் சுருக்கம்", "final_bill": "இறுதி மருத்துவமனை பில்",
        "pharmacy_bills": "மருந்து பில்கள்", "test_reports": "பரிசோதனை அறிக்கைகள்",
        "photo_id": "புகைப்பட அடையாள அட்டை", "bank_details": "வங்கி விவரங்கள்",
    },
}


def speech_language(language: str) -> str:
    """The language the reply is really spoken in: the caller's, if we have full lines for it, else English."""
    return language if language in FLOW else DEFAULT_LANGUAGE


def t(key: str, language: str, **kw) -> str:
    """Scripted line `key` in the caller's language (English if that language has no lines)."""
    lang = speech_language(language)
    text = FLOW[lang].get(key) or FLOW[DEFAULT_LANGUAGE][key]
    return text.format(**kw) if kw else text


def greeting() -> str:
    """Neutral opening: English, names the demo company, recording notice, lists the languages."""
    return (
        f"Hello! Welcome to {spoken_company_name()}. "
        "This is a test assistant. Conversations are recorded to improve it. "
        f"You can speak in English, {greeting_language_list()}. "
        "How can I help you today?"
    )


# ---- formatting done by code, never by the LLM -------------------------------------------

def say_amount(amount: int) -> str:
    return format_indian(amount)


def say_date(d: date, language: str) -> str:
    months = MONTHS[speech_language(language)] if speech_language(language) in MONTHS else MONTHS["en"]
    return f"{d.day} {months[d.month - 1]} {d.year}"


def say_id(value: str) -> str:
    return spell_out(value)


def join_names(names: list[str], language: str) -> str:
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} {t('and', language)} {names[-1]}"


def say_documents(keys, language: str) -> str:
    names = DOCUMENT_NAMES[speech_language(language)]
    return join_names([names[k] for k in keys], language)


def reason_reply(reason: str, language: str) -> str:
    return t(f"reason_{reason}", language)


def all_lines() -> list[str]:
    """Every scripted line in every language, unformatted. Used by tests to check blocked words."""
    lines = [greeting()]
    for block in FLOW.values():
        lines += list(block.values())
    return lines
