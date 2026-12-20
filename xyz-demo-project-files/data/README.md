# Demo data: XYZ Health Insurance (fictional)

| File | Used for |
|---|---|
| `data/customers.json` | Verifying callers, knowing their plan, members, claims and network hospitals. Code reads it; the LLM never invents these values. |
| `docs/policy_wording.md` | The product's full rules: coverage, limits, waiting periods, exclusions, how to claim, grievances. Source for RAG answers. |
| `docs/faq.md` | 16 short answers in English and Hindi, written for voice. Checked first, before RAG. |

The company name lives in `customers.json → company.display_name`. Change it there only.

## Identity check
Policy number (format `HP-` + 8 digits) + the policyholder's date of birth.
Calling for a family member: verify the policyholder first, then ask which member was treated.

## Test personas (who to pretend to be)

| Policy | Holder (DOB) | Language | Good for testing |
|---|---|---|---|
| HP-10023456 | Ramesh Kumar Verma (14 Aug 1972) | Hindi | Family floater with 4 members; calling for mother Kamla Devi; status of settled claim CLM-2026-0011 (part not paid) |
| HP-10023457 | Lakshmi Narayanan (5 Mar 1985) | Tamil | Claim CLM-2026-0027 with documents pending |
| HP-10023458 | Arjun Mehta (2 Dec 1990) | English | Clean new claim (no past claims) |
| HP-10023459 | Priya Sharma (22 Jul 1994) | Hinglish | Claim CLM-2026-0035 under review, for daughter Anaya |
| HP-10023460 | Gopal Singh Rathore (11 Oct 1956) | Hindi, elderly | Claim CLM-2026-0019 with a query raised; 10% co-pay; slow, patient handling |
| HP-10023461 | Fatima Sheikh (17 Apr 1988) | English | Expired policy (ended 31 Aug 2026): agent must not file, explain renewal and offer a callback |

## Values the agent may state (from data, formatted by code)
Policy status and dates, sum insured, members' names and relations, claim status, pending documents, query text,
claimed and settled amounts, hospital network yes/no, plan limits from `plan`.
Never: whether a new claim will be paid or how much.
