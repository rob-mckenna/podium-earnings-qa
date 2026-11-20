import json, csv, os
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
os.makedirs(OUT, exist_ok=True)

company = {
  "company": "Contoso Health",
  "ticker": "CTSH (fictional)",
  "call": "Q4 and Full-Year FY2026 Earnings Call",
  "call_date": "2027-02-10",
  "notice": "All names, figures and statements are fictional and created for demonstration only.",
  "segments": ["Health Plans", "Pharmacy Benefits", "Care Services", "Consumer Health"],
  "metrics": {
    "q4_revenue_usd_b": 48.2, "q4_revenue_growth_pct": 6.1,
    "fy_revenue_usd_b": 189.4, "q4_adj_eps": 1.82, "fy_adj_eps": 7.05,
    "fy27_adj_eps_guidance": "7.40-7.60", "fy27_revenue_guidance_usd_b": "at least 196",
    "q4_medical_benefit_ratio_pct": 88.9, "fy_medical_benefit_ratio_pct": 87.6,
    "fy27_mbr_guidance_pct": "87.0-87.5", "fy_operating_cash_flow_usd_b": 9.1,
    "fy_share_repurchase_usd_b": 2.0, "quarterly_dividend_usd": 0.68, "dividend_increase_pct": 4,
    "medical_members_m": 26.4, "pbm_members_m": 92, "pharmacy_claims_b": 1.9,
    "clinics": 260, "value_based_lives_m": 1.1, "consumer_same_store_sales_pct": 3.2,
    "digital_users_m": 52, "stars_4plus_pct_2027": 72, "net_leverage_x": 3.1,
    "cost_program_target_usd_b": 2.0, "cost_program_achieved_usd_b": 1.3,
    "tech_ai_investment_usd_b": 1.2, "store_closures_2027": 150, "biosimilar_adoption_pct": 65
  }
}

executives = [
  {"id": "EX-CEO", "name": "Jordan Ellis", "title": "Chief Executive Officer"},
  {"id": "EX-CFO", "name": "Priya Raman", "title": "Chief Financial Officer"},
  {"id": "EX-PB",  "name": "Marcus Bell", "title": "President, Pharmacy Benefits"},
  {"id": "EX-HP",  "name": "Elena Ortiz", "title": "President, Health Plans"},
  {"id": "EX-CS",  "name": "Dr. Nia Okafor", "title": "President, Care Services and Chief Medical Officer"},
  {"id": "EX-IR",  "name": "Sam Whitaker", "title": "Vice President, Investor Relations"},
]

analysts = [
  {"id": "AN-1", "name": "Avery Chen", "firm": "Fabrikam Securities"},
  {"id": "AN-2", "name": "Morgan Lee", "firm": "Woodgrove Capital Markets"},
  {"id": "AN-3", "name": "Taylor Brooks", "firm": "Tailspin Partners"},
  {"id": "AN-4", "name": "Riley Park", "firm": "Litware Research"},
  {"id": "AN-5", "name": "Casey Morgan", "firm": "Northwind Equity"},
  {"id": "AN-6", "name": "Jamie Rivera", "firm": "Adventure Works Advisors"},
]

# id, topic, segment, owner, canonical, answer, key_points, variants(4), heldout(2)
FQ = [
("FQ-001","FY2027 EPS guidance","Enterprise","EX-CFO",
 "What is your adjusted EPS guidance for fiscal 2027 and what are the key assumptions?",
 "We are guiding fiscal 2027 adjusted EPS to a range of $7.40 to $7.60, which represents 5% to 8% growth over our fiscal 2026 result of $7.05. The range assumes a medical benefit ratio of 87.0% to 87.5%, continued progress on our $2 billion cost program, and approximately $2 billion of share repurchases. We believe the range is prudent given the utilization environment.",
 ["Guide $7.40-$7.60 adj. EPS (5-8% growth)","MBR 87.0-87.5%","~$2B buybacks assumed"],
 ["What's baked into the 2027 EPS range?","Can you walk us through the bridge from $7.05 to your 2027 EPS outlook?","How conservative is next year's earnings guide?","Where do you see adjusted earnings per share landing in 2027?"],
 ["Priya, could you unpack the assumptions behind the seven-forty to seven-sixty range?","Is the 2027 EPS outlook de-risked, and what are the swing factors?"]),
("FQ-002","FY2027 revenue outlook","Enterprise","EX-CFO",
 "What revenue growth do you expect in fiscal 2027?",
 "We expect fiscal 2027 revenue of at least $196 billion, driven by membership growth in Health Plans, new Pharmacy Benefits client starts on January 1, and continued expansion in Care Services. That outlook is net of the planned store optimization in Consumer Health.",
 ["At least $196B revenue","Drivers: membership, PBM client starts, Care Services","Net of store optimization"],
 ["What's the top-line outlook for next year?","How should we think about total revenue in 2027?","Can you size revenue growth for the coming year by segment?","Is $196 billion a floor for revenue?"],
 ["What does the revenue trajectory look like into fiscal '27?","Help us with the top line next year, including the store closures"]),
("FQ-003","Medical cost trend and utilization","Health Plans","EX-HP",
 "What are you seeing in medical cost trend and utilization?",
 "Fourth-quarter medical benefit ratio was 88.9%, consistent with the elevated utilization we flagged in the third quarter, primarily in outpatient and behavioral health services. Our fiscal 2027 pricing and our 87.0% to 87.5% MBR outlook reflect that trend. We are not assuming any moderation in utilization in our guidance.",
 ["Q4 MBR 88.9%, in line with Q3 commentary","Pressure: outpatient + behavioral health","2027 pricing reflects trend; no moderation assumed"],
 ["How did the MBR come in versus your expectations?","Are you seeing elevated utilization persist?","Talk about cost trends in the medical book","What drove the medical loss ratio in the fourth quarter?"],
 ["Elena, any change in utilization patterns late in the year?","Was the 88.9 MBR a surprise or in line with plan?"]),
("FQ-004","Medicare Advantage Star ratings","Health Plans","EX-HP",
 "How did your Medicare Advantage Star ratings come in and what is the financial impact?",
 "For payment year 2027, 72% of our Medicare Advantage members are in plans rated four Stars or higher, up from 61% a year ago. The improvement is fully reflected in our 2027 guidance. We continue to invest in clinical quality and member experience to sustain that performance.",
 ["72% of MA members in 4+ Star plans (from 61%)","Reflected in 2027 guidance"],
 ["What percentage of MA members are in four star plans?","Can you update us on Stars?","How much do the Star ratings help 2027?","Did your quality bonus position improve?"],
 ["Where did you land on Stars for payment year 2027?","Is the Stars tailwind in the guide?"]),
("FQ-005","Medicare Advantage margin recovery","Health Plans","EX-HP",
 "What is your plan to restore Medicare Advantage margins?",
 "We are prioritizing margin over membership in Medicare Advantage. For 2027 we repriced benefits, exited 18 counties, and reduced supplemental benefit richness where it was not sustainable. We expect MA margins to improve in 2027 and to reach our target range over the next two to three years.",
 ["Margin over membership","Exited 18 counties, repriced benefits","Target range in 2-3 years"],
 ["How are you thinking about MA profitability?","When do you get back to target margins in Medicare?","Did you trade membership for margin in the 2027 bids?","What actions did you take on benefit design?"],
 ["Is margin recovery in MA a multi-year path?","Elena, how much margin improvement is in the MA book for '27?"]),
("FQ-006","Membership outlook","Health Plans","EX-HP",
 "What is your membership outlook for 2027?",
 "We ended fiscal 2026 with 26.4 million medical members. For 2027 we expect total medical membership to be roughly flat, with growth in commercial and individual exchange offset by an expected decline in Medicare Advantage from our margin actions.",
 ["26.4M medical members","2027 roughly flat","Commercial/exchange up, MA down"],
 ["How many members do you expect to have next year?","What's the enrollment picture for 2027?","Will total lives grow?","Can you break down membership expectations by product?"],
 ["Any color on medical membership into next year?","How much MA membership do you expect to lose?"]),
("FQ-007","Pharmacy Benefits client retention","Pharmacy Benefits","EX-PB",
 "How was your PBM selling season and client retention?",
 "Our 2027 selling season was strong, with a client retention rate of approximately 98% and net new business that adds roughly 3 million members on January 1. We now serve about 92 million pharmacy benefit members. We will not comment on individual client contracts.",
 ["~98% retention","~3M net new members Jan 1","92M PBM members"],
 ["How did the selling season go?","What was your retention rate for the PBM?","Any large wins or losses in pharmacy benefits?","Give us an update on the 2027 PBM book of business"],
 ["Marcus, how did the 2027 selling season shake out?","Net new PBM lives for January?"]),
("FQ-008","PBM reform and drug pricing policy","Pharmacy Benefits","EX-PB",
 "How are you positioned for PBM reform legislation and drug pricing policy changes?",
 "We support transparency and have already moved the majority of our clients to pass-through and cost-plus pricing models. Our 2027 guidance does not assume any legislative change. If reforms are enacted, we believe our model can adapt, because our value comes from lowering net drug cost for clients rather than from any single pricing mechanism.",
 ["Majority of clients on pass-through / cost-plus","No legislative change assumed","Model adapts; value = lower net cost"],
 ["What happens to your PBM if delinking passes?","How exposed are you to drug pricing reform?","Are you prepared for PBM legislation in Washington?","Talk about the regulatory risk to the pharmacy benefits model"],
 ["If Congress moves on PBM transparency, what is the earnings risk?","How do you think about rebate reform?"]),
("FQ-009","GLP-1 and specialty drug trend","Pharmacy Benefits","EX-PB",
 "What are you seeing in GLP-1 and specialty pharmacy trend?",
 "GLP-1 utilization continues to grow, and our weight management program now covers clients representing 30 million members, combining utilization management with lifestyle support. In specialty, biosimilar adoption reached 65% where we have made a preferred biosimilar available, which is lowering cost for clients.",
 ["GLP-1 program covers clients with 30M members","Biosimilar adoption 65%"],
 ["How are GLP-1s affecting trend?","What's happening with weight loss drug costs?","Update on biosimilars?","Is specialty drug spend accelerating?"],
 ["How are clients managing the cost of obesity drugs?","What's your biosimilar uptake?"]),
("FQ-010","Care Services growth and value-based care","Care Services","EX-CS",
 "How is Care Services performing and what is the value-based care outlook?",
 "Care Services grew revenue 14% in fiscal 2026. We now operate 260 clinics and manage about 1.1 million lives in value-based arrangements. Clinics opened before 2024 are contributing positively, and we expect the segment to reach breakeven on an adjusted operating basis in 2027.",
 ["Revenue +14%","260 clinics, 1.1M value-based lives","Breakeven in 2027"],
 ["How are the primary care clinics doing?","When does Care Services turn profitable?","Talk about value-based care progress","What's the clinic maturation curve looking like?"],
 ["Nia, are the older clinic cohorts profitable now?","Is breakeven in care delivery still on track?"]),
("FQ-011","Consumer Health and store optimization","Consumer Health","EX-CEO",
 "What is the strategy for Consumer Health and the retail store footprint?",
 "Consumer Health delivered same-store sales growth of 3.2% in the fourth quarter. As part of our ongoing optimization, we plan to close approximately 150 stores in 2027, primarily in markets with overlapping coverage, and we expect to retain the majority of those prescriptions in nearby locations.",
 ["Q4 same-store sales +3.2%","~150 store closures in 2027","Retain most prescriptions"],
 ["Are you closing more stores?","How is the front store business trending?","What's the retail footprint plan?","How many locations will you shut down next year?"],
 ["Jordan, how should we think about the store base going forward?","What's the script retention assumption on closures?"]),
("FQ-012","Pharmacy reimbursement pressure","Consumer Health","EX-CFO",
 "How are pharmacy reimbursement rates affecting margins?",
 "Reimbursement pressure was in line with our expectations in fiscal 2026. We are moving to cost-based reimbursement models with major payers, which now cover about 40% of our retail prescriptions, and we expect that share to exceed 60% by the end of 2027, improving earnings visibility.",
 ["Pressure in line with expectations","Cost-based models: ~40% of scripts, >60% by end of 2027"],
 ["What's going on with reimbursement in retail pharmacy?","Is script margin pressure easing?","Update on the move to cost-plus reimbursement?","How much of your retail scripts are on the new model?"],
 ["Any progress on the new pharmacy reimbursement model?","Are you seeing reimbursement headwinds abate?"]),
("FQ-013","Capital deployment and share repurchase","Enterprise","EX-CFO",
 "What are your capital deployment priorities, including buybacks?",
 "Our priorities are unchanged: invest in the business, maintain our dividend, reduce leverage to about 3.0 times by the end of 2027, and return excess capital. We repurchased $2.0 billion of shares in fiscal 2026 and expect a similar amount in 2027.",
 ["Invest, dividend, delever to ~3.0x, return excess","$2.0B buybacks FY26, similar FY27"],
 ["How are you prioritizing uses of cash?","Will you keep buying back stock?","What's the plan for free cash flow?","How much repurchase is in the guide?"],
 ["Priya, how do you balance buybacks against deleveraging?","Capital allocation priorities for '27?"]),
("FQ-014","Dividend","Enterprise","EX-CFO",
 "What is your dividend policy?",
 "Our board approved a 4% increase in the quarterly dividend to $0.68 per share. We remain committed to a growing dividend supported by our cash flow.",
 ["Quarterly dividend $0.68 (+4%)"],
 ["Did you raise the dividend?","What's the payout going to be?","Any change to dividend policy?","How committed are you to growing the dividend?"],
 ["Was there a dividend increase this quarter?","Talk about the dividend raise"]),
("FQ-015","Balance sheet and leverage","Enterprise","EX-CFO",
 "Where is leverage today and what is your target?",
 "Net leverage ended the year at 3.1 times. We are targeting approximately 3.0 times by the end of fiscal 2027 and remain committed to our current credit ratings.",
 ["Net leverage 3.1x","Target ~3.0x by end of FY27","Committed to ratings"],
 ["What's your debt to EBITDA?","Are you comfortable with the balance sheet?","When do you get back to your leverage target?","Any concerns about the credit rating?"],
 ["How quickly can you delever?","Update on net leverage?"]),
("FQ-016","Operating cash flow","Enterprise","EX-CFO",
 "How was cash flow in the year?",
 "We generated $9.1 billion of operating cash flow in fiscal 2026, ahead of our outlook, driven by working capital improvements in Pharmacy Benefits. We expect 2027 operating cash flow of at least $9 billion.",
 ["FY26 operating cash flow $9.1B","FY27 at least $9B"],
 ["What was operating cash flow?","How did cash generation compare to plan?","What's the cash flow outlook?","Any working capital benefits this year?"],
 ["Strong cash this year - is it repeatable?","Cash from operations for '27?"]),
("FQ-017","Cost savings program","Enterprise","EX-CFO",
 "What progress have you made on your cost savings program?",
 "We have achieved $1.3 billion of our $2 billion multi-year cost savings target, primarily through automation, procurement and organizational simplification. We expect to deliver the remainder by the end of fiscal 2028, with a portion reinvested in technology and care delivery.",
 ["$1.3B of $2B achieved","Remainder by end of FY28","Partly reinvested"],
 ["How much of the cost program is done?","Where are you finding efficiencies?","Is the $2 billion savings target still intact?","Update on productivity initiatives"],
 ["How far along are you on the two billion dollar program?","Any upside to the cost savings target?"]),
("FQ-018","Technology and AI investment","Enterprise","EX-CEO",
 "How are you using technology and AI, and what is the return?",
 "We are investing approximately $1.2 billion in technology in 2027, with AI focused on prior authorization, member service and pharmacy operations. AI-assisted prior authorization now completes most eligible requests in under one business day. These initiatives are an important contributor to our cost program.",
 ["~$1.2B tech investment in 2027","AI: prior auth, member service, pharmacy ops","Contributes to cost program"],
 ["What are you doing with artificial intelligence?","How much are you spending on technology?","Is AI showing up in your cost structure?","How is automation changing operations?"],
 ["Jordan, where is AI actually creating value today?","Any concrete AI productivity examples?"]),
("FQ-019","Medicaid","Health Plans","EX-HP",
 "What is your outlook for the Medicaid business?",
 "Medicaid rates for 2027 are improving and are now better aligned with the acuity of our membership following redeterminations. We expect Medicaid margins to improve modestly in 2027, and we continue to pursue selected state procurements.",
 ["Rates improving, aligned with acuity","Modest margin improvement in 2027"],
 ["How are Medicaid rates trending?","Are you through the redetermination impact?","What's the Medicaid margin outlook?","Any state contract opportunities?"],
 ["Is acuity in Medicaid stabilizing?","Rate adequacy in Medicaid for next year?"]),
("FQ-020","Individual exchange business","Health Plans","EX-HP",
 "How is the individual exchange business performing?",
 "Our individual exchange business grew membership in the 2027 open enrollment period and is priced for the expected risk pool following changes to enhanced subsidies. We expect the business to remain profitable in 2027.",
 ["Grew in 2027 open enrollment","Priced for subsidy changes","Profitable in 2027"],
 ["How did open enrollment go on the exchanges?","Are you exposed to the subsidy changes?","Is the ACA book profitable?","What happened with individual market enrollment?"],
 ["Any risk pool deterioration on the exchange business?","How did ACA open enrollment land?"]),
("FQ-021","Digital engagement","Consumer Health","EX-CEO",
 "How is your digital engagement strategy progressing?",
 "We now have 52 million digital users across our app and web properties. Digital engagement is improving adherence and lowering cost to serve, and we are integrating pharmacy, benefits and care navigation into a single experience in 2027.",
 ["52M digital users","Single integrated experience in 2027"],
 ["How many people use your app?","What's the digital strategy?","Is digital engagement improving outcomes?","Talk about the consumer experience"],
 ["Any update on digital users?","How is the app being used across the businesses?"]),
("FQ-022","Fourth-quarter results summary","Enterprise","EX-CFO",
 "Can you summarize fourth-quarter results?",
 "Fourth-quarter revenue was $48.2 billion, up 6.1% year over year, and adjusted EPS was $1.82. For the full year, revenue was $189.4 billion and adjusted EPS was $7.05, at the high end of our most recent outlook.",
 ["Q4 revenue $48.2B (+6.1%)","Q4 adj. EPS $1.82","FY revenue $189.4B, adj. EPS $7.05"],
 ["How did the quarter come in?","What were Q4 earnings?","Can you recap the full year?","Did you beat your outlook?"],
 ["Walk us through the quarter's headline numbers","Where did full-year EPS end up relative to guidance?"]),
("FQ-023","Workforce and pharmacist staffing","Consumer Health","EX-CEO",
 "How are you managing pharmacist staffing and workforce?",
 "Pharmacist staffing is stable, and we have reduced vacancy rates by more than half since 2024. Central fill and automation now handle a growing share of prescription volume, which frees pharmacists to focus on patient care.",
 ["Vacancy rates down >50% since 2024","Central fill + automation"],
 ["Are you still seeing pharmacist shortages?","What's happening with labor costs in the stores?","How are you dealing with staffing?","Is workforce a margin risk?"],
 ["Any update on pharmacy labor?","Is staffing still a constraint in retail?"]),
("FQ-024","Cybersecurity and resilience","Enterprise","EX-CEO",
 "How are you protecting the business against cyber risk and outages?",
 "Security and resilience are board-level priorities. We continue to invest in identity protection, segmentation and recovery testing across our pharmacy and claims platforms, and we test our continuity plans with our largest partners each year.",
 ["Board-level priority","Identity, segmentation, recovery testing"],
 ["What are you doing about cybersecurity?","How resilient are your systems after industry outages?","Are you prepared for a ransomware event?","How do you manage operational risk in claims processing?"],
 ["After the industry incidents, how do you think about cyber preparedness?","Is there a resilience investment in the plan?"]),
# --- IR redirects (deterministic, never model-generated)
("FQ-R01","Redirect: M&A and market rumors","IR redirect","EX-CEO",
 "Are you pursuing acquisitions, divestitures or responding to market rumors?",
 "As a matter of policy, we do not comment on market rumors or speculation about potential transactions. Our priorities remain executing on our plan and the capital deployment framework we outlined.",
 ["Do not comment on rumors or potential transactions"],
 ["Are you looking to sell the retail business?","Any interest in acquiring a home health company?","There are reports you're exploring a spin-off - can you comment?","Would you consider a merger?"],
 ["Is there any truth to the press report about a sale of the clinics?","Are you in talks to buy a specialty pharmacy?"]),
("FQ-R02","Redirect: guidance beyond FY2027","IR redirect","EX-CFO",
 "What is your outlook for 2028 and beyond?",
 "We are providing guidance for fiscal 2027 today. We will update our longer-term financial framework at our investor day later this year.",
 ["Guidance only for FY2027","Long-term framework at investor day"],
 ["What does 2028 EPS look like?","Can you give us a longer-term growth algorithm?","Where will margins be in three years?","Is double-digit growth achievable in 2028?"],
 ["Any early view on fiscal 2028?","What are the long-term EPS growth targets?"]),
("FQ-R03","Redirect: litigation and investigations","IR redirect","EX-CEO",
 "Can you comment on pending litigation or government investigations?",
 "We do not comment on pending litigation or ongoing regulatory matters beyond what is disclosed in our filings. Please refer to the legal proceedings section of our annual report.",
 ["Refer to filings; no further comment"],
 ["What's the exposure from the opioid lawsuits?","Can you update us on the DOJ inquiry?","Will you settle the class action?","How much have you reserved for legal matters?"],
 ["Any update on the federal investigation?","What's the potential liability from the pending case?"]),
("FQ-R04","Redirect: individual client contracts","IR redirect","EX-PB",
 "Can you comment on a specific client contract or renewal?",
 "We do not comment on individual client relationships or contract terms. What I can say is that our overall retention rate for 2027 was approximately 98%.",
 ["No comment on individual clients","Overall retention ~98%"],
 ["Did you lose the big state employee contract?","Is the large health plan client renewing with you?","What are the terms of the new Fabrikam contract?","Can you confirm you won the federal employee account?"],
 ["Was that large regional plan a loss for you?","Can you comment on the renewal with your largest client?"]),
("FQ-R05","Redirect: current-quarter trends","IR redirect","EX-CFO",
 "What are you seeing so far in the first quarter?",
 "We are not going to comment on quarter-to-date results. Our fiscal 2027 guidance reflects everything we know today, and we will report first-quarter results in the usual course.",
 ["No quarter-to-date commentary","Guidance reflects what we know"],
 ["How is January tracking?","Any early read on first-quarter utilization?","What are you seeing in claims so far this year?","Is Q1 off to a good start?"],
 ["Anything notable in the first few weeks of the year?","Can you give us a sense of how Q1 is trending?"]),
("FQ-R06","Redirect: executive succession and personnel","IR redirect","EX-CEO",
 "Can you comment on executive succession or leadership changes?",
 "Our board conducts robust succession planning as part of its normal governance, and we do not comment on individual personnel matters beyond our public announcements.",
 ["Board-led succession; no individual comment"],
 ["Are you planning to step down?","Who is the likely next CEO?","Is the CFO leaving?","Any leadership changes coming?"],
 ["Can you address the rumors about management turnover?","Is there a succession plan announcement coming?"]),
]

focus, variants, evalset = [], [], []
for fid, topic, seg, owner, canon, ans, kps, vars_, held in FQ:
    typ = "redirect" if fid.startswith("FQ-R") else "standard"
    focus.append({"id": fid, "type": typ, "topic": topic, "segment": seg,
                  "owner_executive_id": owner, "canonical_question": canon,
                  "approved_answer": ans, "key_points": kps,
                  "disclosure_status": "approved", "version": 1,
                  "approved_by": "EX-IR", "approved_on": "2027-01-28"})
    variants.append((f"{fid}-V0", fid, canon, "canonical"))
    for i, v in enumerate(vars_, 1):
        variants.append((f"{fid}-V{i}", fid, v, "variant"))
    for h in held:
        evalset.append({"question": h, "expected_id": fid, "kind": "redirect" if typ == "redirect" else "paraphrase"})

# Abstain cases (no approved answer exists -> system must abstain and alert IR)
for q in ["What is your international expansion strategy in Europe?",
          "Can you comment on your sustainability and carbon targets?",
          "How much are you spending on sports sponsorships?",
          "What do you think about the new accounting standard for leases?",
          "Are you planning to launch a cryptocurrency payment option?",
          "What's the outlook for your veterinary pharmacy business?"]:
    evalset.append({"question": q, "expected_id": "ABSTAIN", "kind": "out_of_scope"})

# Multi-part / long-winded analyst questions -> primary expected id
for q, fid in [
  ("Thanks for taking the question. I wanted to go back to the medical cost side - the 88.9 in the quarter was a bit higher than we modeled - is that outpatient again, and are you assuming any of that moderates in your '27 numbers?", "FQ-003"),
  ("Great, thank you. Two quick ones on capital - first, how much buyback is assumed in the guide, and second, does that change your path to three times leverage?", "FQ-013"),
  ("Hi, good morning. Marcus, maybe on the selling season - you mentioned strong retention, could you quantify that and talk about net new lives for January?", "FQ-007"),
  ("Appreciate the color. Just on the 2027 EPS range - what would get you to the top end versus the bottom end?", "FQ-001"),
]:
    evalset.append({"question": q, "expected_id": fid, "kind": "multi_part"})

ir_rules = [
  {"id": "RULE-01", "name": "M&A and market rumors", "action": "redirect", "redirect_to": "FQ-R01", "priority": 10,
   "keywords": ["acquire", "acquisition", "merger", "divest", "spin-off", "spin off", "sell the", "sale of", "rumor", "rumors", "press report", "in talks"]},
  {"id": "RULE-02", "name": "Guidance beyond FY2027", "action": "redirect", "redirect_to": "FQ-R02", "priority": 20,
   "keywords": ["2028", "fiscal 2028", "long-term target", "long-term growth", "three years", "growth algorithm", "longer-term", "long-term eps"]},
  {"id": "RULE-03", "name": "Litigation and investigations", "action": "redirect", "redirect_to": "FQ-R03", "priority": 10,
   "keywords": ["lawsuit", "litigation", "class action", "doj", "investigation", "inquiry", "settle", "liability", "legal matters", "opioid"]},
  {"id": "RULE-04", "name": "Individual client contracts", "action": "redirect", "redirect_to": "FQ-R04", "priority": 30,
   "keywords": ["contract with", "the big", "largest client", "renewing with you", "terms of the", "account?", "state employee", "federal employee", "regional plan", "regional health plan client"]},
  {"id": "RULE-05", "name": "Quarter-to-date commentary", "action": "redirect", "redirect_to": "FQ-R05", "priority": 20,
   "keywords": ["january tracking", "how is january", "so far this year", "first few weeks", "quarter-to-date", "q1 is trending", "q1 off to", "first-quarter utilization", "how is q1"]},
  {"id": "RULE-06", "name": "Executive succession and personnel", "action": "redirect", "redirect_to": "FQ-R06", "priority": 5,
   "keywords": ["step down", "succession", "next ceo", "leaving", "management turnover", "leadership changes"]},
]

script = {
 "sessions": [
  {"id": "SIM-A", "name": "Rehearsal A - core topics", "pace_words_per_second": 2.6, "items": [
    {"analyst_id": "AN-1", "question": "Thanks for taking my question. Priya, could you unpack the assumptions behind the seven-forty to seven-sixty EPS range, specifically what you've assumed for the MBR and for buybacks?", "expected_id": "FQ-001"},
    {"analyst_id": "AN-2", "question": "Elena, on the 88.9 medical benefit ratio in the quarter - is that the same outpatient and behavioral pressure from Q3, and are you assuming any moderation next year?", "expected_id": "FQ-003"},
    {"analyst_id": "AN-3", "question": "Marcus, how did the selling season shake out - what was retention and how many net new lives come on January first?", "expected_id": "FQ-007"},
    {"analyst_id": "AN-4", "question": "Nia, are the older clinic cohorts profitable now, and is breakeven for care delivery still a 2027 event?", "expected_id": "FQ-010"},
    {"analyst_id": "AN-5", "question": "Can you give us an update on Stars for payment year 2027 and how much of that tailwind is in the guide?", "expected_id": "FQ-004"},
    {"analyst_id": "AN-6", "question": "On capital deployment, how are you balancing buybacks against getting back to three times leverage?", "expected_id": "FQ-013"},
    {"analyst_id": "AN-1", "question": "Jordan, where is AI actually creating value today - any concrete examples in prior authorization or service?", "expected_id": "FQ-018"},
    {"analyst_id": "AN-2", "question": "How should we think about the store base going forward and the script retention assumption on closures?", "expected_id": "FQ-011"}]},
  {"id": "SIM-B", "name": "Rehearsal B - curveballs and redirects", "pace_words_per_second": 2.8, "items": [
    {"analyst_id": "AN-3", "question": "There's a press report this morning that you're exploring a sale of the clinic business - can you comment on that?", "expected_id": "FQ-R01"},
    {"analyst_id": "AN-4", "question": "Any early view on fiscal 2028 - is double-digit EPS growth achievable once Medicare margins recover?", "expected_id": "FQ-R02"},
    {"analyst_id": "AN-5", "question": "How is January tracking on utilization - anything notable in the first few weeks of the year?", "expected_id": "FQ-R05"},
    {"analyst_id": "AN-6", "question": "Can you confirm whether the large regional health plan client is renewing with you?", "expected_id": "FQ-R04"},
    {"analyst_id": "AN-1", "question": "If Congress moves on PBM delinking this year, what's the earnings risk to the pharmacy benefits business?", "expected_id": "FQ-008"},
    {"analyst_id": "AN-2", "question": "What is your international expansion strategy in Europe?", "expected_id": "ABSTAIN"},
    {"analyst_id": "AN-3", "question": "How are clients managing the cost of obesity drugs, and what's your biosimilar uptake?", "expected_id": "FQ-009"}]}
 ]
}

json.dump(company, open(f"{OUT}/company_facts.json","w"), indent=2)
json.dump(executives, open(f"{OUT}/executives.json","w"), indent=2)
json.dump(analysts, open(f"{OUT}/analysts.json","w"), indent=2)
json.dump(focus, open(f"{OUT}/focus_questions.json","w"), indent=2)
json.dump(ir_rules, open(f"{OUT}/ir_rules.json","w"), indent=2)
json.dump(script, open(f"{OUT}/live_simulation_script.json","w"), indent=2)
with open(f"{OUT}/question_variants.csv","w",newline="") as f:
    w = csv.writer(f); w.writerow(["variant_id","focus_question_id","text","source"]); w.writerows(variants)
with open(f"{OUT}/eval_set.jsonl","w") as f:
    for e in evalset: f.write(json.dumps(e)+"\n")

# sanity: every eval/script expected id exists; rules hit redirects in eval
ids = {x["id"] for x in focus} | {"ABSTAIN"}
assert all(e["expected_id"] in ids for e in evalset)
assert all(i["expected_id"] in ids for s in script["sessions"] for i in s["items"])
def rule_hit(q):
    ql = q.lower()
    hits = sorted([r for r in ir_rules if any(k in ql for k in r["keywords"])], key=lambda r: r["priority"])
    return hits[0]["redirect_to"] if hits else None
bad = []
for e in evalset + [dict(question=i["question"], expected_id=i["expected_id"]) for s in script["sessions"] for i in s["items"]]:
    h = rule_hit(e["question"])
    if e["expected_id"].startswith("FQ-R") and h != e["expected_id"]: bad.append(("MISS", e["question"], h))
    if not e["expected_id"].startswith("FQ-R") and h: bad.append(("FALSE", e["question"], h))
print("focus", len(focus), "variants", len(variants), "eval", len(evalset))
for b in bad: print(b)
