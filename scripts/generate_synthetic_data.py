#!/usr/bin/env python3
"""Generate the Podium synthetic demo data set (deterministic, seeded).

Everything produced here is FICTIONAL: Contoso Health, its executives, analysts,
analyst firms and every figure. Requires Python 3.10+ standard library and reportlab.

    python scripts/generate_synthetic_data.py          # writes into ./data

Outputs (data/):
  focus_questions.json      approved focus-question blocks (+ key points, if-pressed children, internal notes)
  focus_questions.pdf       the IR collateral PDF that the ingestion pipeline consumes
  collateral_layout.json    Document-Intelligence-shaped layout of the PDF (for the offline mock) + ground truth
  question_variants.csv     indexed phrasings (canonical, variants, synonym variants, follow-ups)
  eval_set.jsonl            held-out retrieval evaluation set
  practice_answers.jsonl    labelled executive answers for grading evaluation
  synonyms.json             Azure AI Search synonym map (Solr format) + readable groups
  ir_rules.json             deterministic IR redirect rules
  reminders.json            keyword-triggered approved reminder cards (live mode)
  analyst_personas.json     fictional analysts used by rehearsal and live simulation
  live_simulation_script.json  scripted multi-speaker call with expected matches
  executives.json, company_facts.json
"""
from __future__ import annotations

import csv
import json
import os
import random
import re

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

SEED = 20270210
OUT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data"))
APPROVED_ON = "2027-01-28"
GREY = "#D9D9D9"

# --------------------------------------------------------------------------------------
# Company, people
# --------------------------------------------------------------------------------------
COMPANY = {
    "company": "Contoso Health",
    "ticker": "none (fictional company)",
    "call": "4Q FY2026 Earnings Call",
    "call_date": "2027-02-10",
    "notice": "All names, figures and statements are fictional and created for demonstration only.",
    "sections": ["Enterprise", "Health Benefits", "Pharmacy Services", "Care Delivery", "Consumer Wellness", "IR Redirects"],
    "metrics": {
        "q4_revenue_usd_b": 48.2, "q4_revenue_growth_pct": 6.1, "fy_revenue_usd_b": 189.4,
        "q4_adj_eps": 1.82, "fy_adj_eps": 7.05, "fy27_adj_eps_guidance": "7.40-7.60",
        "fy27_revenue_guidance_usd_b": "at least 196", "q4_medical_benefit_ratio_pct": 88.9,
        "fy27_mbr_guidance_pct": "87.0-87.5", "days_claims_payable": 46.2,
        "fy_operating_cash_flow_usd_b": 9.1, "fy27_operating_cash_flow_usd_b": "at least 9",
        "fy_share_repurchase_usd_b": 2.0, "quarterly_dividend_usd": 0.68, "dividend_increase_pct": 4,
        "medical_members_m": 26.4, "part_d_members_m": 5.8, "pbm_members_m": 92, "pbm_retention_pct": 98,
        "glp1_program_members_m": 30, "biosimilar_adoption_pct": 65, "contract_pharmacy_share_of_ps_revenue_pct": "<2",
        "clinics": 260, "value_based_lives_m": 1.1, "care_delivery_revenue_growth_pct": 14,
        "same_store_sales_pct": 3.2, "store_closures_2027": 150, "cost_based_reimbursement_share_pct": 40,
        "digital_users_m": 52, "stars_4plus_pct_py2027": 72, "stars_4plus_pct_py2026": 61,
        "net_leverage_x": 3.1, "leverage_target_x": 3.0, "cost_program_target_usd_b": 2.0,
        "cost_program_achieved_usd_b": 1.3, "tech_investment_usd_b": 1.2,
    },
}

EXECUTIVES = [
    {"id": "EX-CEO", "name": "Jordan Avery", "title": "Chief Executive Officer", "label": "Jordan Avery (CEO)", "placemat_id": "PM-CEO"},
    {"id": "EX-CFO", "name": "Morgan Lee", "title": "Chief Financial Officer", "label": "Morgan Lee (CFO)", "placemat_id": "PM-CFO"},
    {"id": "EX-HB", "name": "Elena Ortiz", "title": "President, Health Benefits", "label": "Elena Ortiz (President, Health Benefits)", "placemat_id": "PM-HB"},
    {"id": "EX-PS", "name": "Priya Raman", "title": "President, Pharmacy Services", "label": "Priya Raman (President, Pharmacy Services)", "placemat_id": "PM-PS"},
    {"id": "EX-CD", "name": "Dr. Nia Okafor", "title": "President, Care Delivery and Chief Medical Officer", "label": "Dr. Nia Okafor (President, Care Delivery)", "placemat_id": "PM-CD"},
    {"id": "EX-IR", "name": "Sam Whitaker", "title": "Vice President, Investor Relations", "label": "Sam Whitaker (VP, Investor Relations)", "placemat_id": None},
]
EXEC = {e["id"]: e for e in EXECUTIVES}

PERSONAS = [
    {"id": "AN-1", "name": "Avery Chen", "firm": "Fabrikam Securities", "style": "numbers-driven",
     "description": "Precise and quantitative. Asks for bridges, ranges and drivers; almost always follows up on the top versus bottom of a range.",
     "focus_sections": ["Enterprise", "Health Benefits"], "follow_up_probability": 0.8, "multi_part_probability": 0.3,
     "interrupts": False, "voice_hint": "calm, measured", "opener": "Thanks for taking my question."},
    {"id": "AN-2", "name": "Taylor Brooks", "firm": "Woodgrove Capital Markets", "style": "policy skeptic",
     "description": "Focuses on regulation and policy risk (PBM reform, 340B, Part D). Pushes back when answers are general.",
     "focus_sections": ["Pharmacy Services"], "follow_up_probability": 0.6, "multi_part_probability": 0.4,
     "interrupts": True, "voice_hint": "brisk, slightly impatient", "opener": "Hi, good morning."},
    {"id": "AN-3", "name": "Riley Park", "firm": "Tailspin Partners", "style": "rapid multi-part",
     "description": "Packs two or three questions into one turn across different segments.",
     "focus_sections": ["Pharmacy Services", "Consumer Wellness", "Enterprise"], "follow_up_probability": 0.3, "multi_part_probability": 0.9,
     "interrupts": False, "voice_hint": "fast, energetic", "opener": "Great, thanks. Two quick ones."},
    {"id": "AN-4", "name": "Casey Novak", "firm": "Northwind Equity", "style": "strategy and long term",
     "description": "Probes strategy, portfolio and the long-term outlook; likely to test disclosure boundaries (rumors, beyond-guidance years).",
     "focus_sections": ["Enterprise", "Care Delivery", "Health Benefits"], "follow_up_probability": 0.5, "multi_part_probability": 0.3,
     "interrupts": False, "voice_hint": "deliberate, probing", "opener": "Thanks, and congratulations on the year."},
    {"id": "AN-5", "name": "Jamie Rivera", "firm": "Litware Research", "style": "operational detail",
     "description": "Friendly, operational questions (Medicaid rates, staffing, stores); sometimes on a noisy line and talks over answers.",
     "focus_sections": ["Health Benefits", "Consumer Wellness"], "follow_up_probability": 0.5, "multi_part_probability": 0.5,
     "interrupts": True, "voice_hint": "warm, conversational", "opener": "Hey, good morning everyone."},
]

PLACEMATS = [
    ("PM-CEO", "EX-CEO", "Strategy, Consumer Wellness, technology and resilience",
     ["We delivered fiscal 2026 at the high end of our outlook.", "Consumer Wellness is being optimized; digital engagement keeps growing.",
      "Technology and AI investments support the cost program."]),
    ("PM-CFO", "EX-CFO", "Results, guidance and capital",
     ["FY2027 adjusted EPS guidance $7.40 to $7.60.", "Revenue of at least $196 billion; operating cash flow of at least $9 billion.",
      "Capital priorities unchanged; leverage to about 3.0 times by end of FY2027."]),
    ("PM-HB", "EX-HB", "Health Benefits",
     ["Q4 MBR of 88.9% in line with Q3 commentary; FY2027 MBR outlook 87.0% to 87.5%.",
      "Margin over membership in Medicare Advantage.", "72% of MA members in plans rated four stars or higher."]),
    ("PM-PS", "EX-PS", "Pharmacy Services",
     ["Selling season: about 98% retention and about 3 million net new members.", "Positioned for reform: majority of clients on pass-through or cost-plus pricing.",
      "340B exposure limited; GLP-1 and biosimilar programs lowering cost."]),
    ("PM-CD", "EX-CD", "Care Delivery",
     ["Revenue up 14%; 260 clinics; about 1.1 million value-based lives.", "Breakeven on adjusted operating income expected in 2027."]),
]


# --------------------------------------------------------------------------------------
# Focus questions
#   kps: (text, required)   if_pressed: (trigger, [bullets], [indexed question, held-out question])
# --------------------------------------------------------------------------------------
def fq(id, topic, section, owner, canonical, answer, kps, variants, heldout, if_pressed=(), internal=(), multi_page=False, syn=()):
    return dict(id=id, topic=topic, section=section, owner=owner, canonical=canonical, answer=list(answer), kps=list(kps),
                variants=list(variants), heldout=list(heldout), if_pressed=list(if_pressed), internal=list(internal),
                multi_page=multi_page, syn=list(syn))


FQ = [
    # ---------------- Enterprise
    fq("FQ-001", "FY2027 EPS guidance", "Enterprise", "EX-CFO",
       "What is your adjusted EPS guidance for fiscal 2027 and what are the key assumptions?",
       ["We are guiding fiscal 2027 adjusted EPS to $7.40 to $7.60, which is 5% to 8% growth over our fiscal 2026 result of $7.05.",
        "The range assumes a medical benefit ratio of 87.0% to 87.5% and approximately $2.0 billion of share repurchases.",
        "It includes continued progress on our $2 billion cost savings program.",
        "We believe the range is prudent given the current utilization environment."],
       [("Adjusted EPS guidance of $7.40 to $7.60", True),
        ("5% to 8% growth over fiscal 2026 adjusted EPS of $7.05", True),
        ("Assumes a medical benefit ratio of 87.0% to 87.5%", True),
        ("Assumes about $2.0 billion of share repurchases", True),
        ("The range is prudent given the utilization environment", False)],
       ["What's baked into the 2027 EPS range?", "Can you walk us through the bridge from $7.05 to your 2027 EPS outlook?",
        "How conservative is next year's earnings guide?", "Where do you see adjusted earnings per share landing in 2027?"],
       ["Morgan, could you unpack the assumptions behind the seven-forty to seven-sixty range?",
        "Is the 2027 EPS outlook de-risked, and what are the swing factors?"],
       if_pressed=[
           ("the top versus the bottom of the range",
            ["The top end assumes utilization in line with our pricing and full delivery of 2027 cost savings.",
             "The bottom end assumes utilization stays at fourth-quarter levels for the full year."],
            ["What gets you to the top end versus the bottom end of the EPS range?", "What would put you at the low end of the EPS guide?"]),
           ("quarterly earnings cadence",
            ["We expect roughly 55% of full-year adjusted EPS in the first half, consistent with seasonal patterns in Health Benefits."],
            ["How should we think about the quarterly earnings cadence in 2027?", "What share of EPS lands in the first half?"])],
       internal=["Board approved the range on Jan 26; do not discuss the $7.30 downside scenario."],
       multi_page=True, syn=["What is the earnings per share guide for next year?"]),
    fq("FQ-002", "FY2027 revenue outlook", "Enterprise", "EX-CFO",
       "What revenue growth do you expect in fiscal 2027?",
       ["We expect fiscal 2027 revenue of at least $196 billion.",
        "Growth is driven by membership in Health Benefits, new Pharmacy Services client starts on January 1, and continued expansion in Care Delivery.",
        "The outlook is net of the planned store optimization in Consumer Wellness."],
       [("Revenue of at least $196 billion", True),
        ("Drivers: Health Benefits membership, Pharmacy Services client starts, Care Delivery expansion", True),
        ("Net of the store optimization in Consumer Wellness", False)],
       ["What's the top-line outlook for next year?", "How should we think about total revenue in 2027?",
        "Can you size revenue growth for the coming year?", "Is $196 billion a floor for revenue?"],
       ["What does the revenue trajectory look like into fiscal '27?", "Help us with the top line next year, including the store closures"],
       if_pressed=[("segment mix of revenue growth",
                    ["Pharmacy Services remains the largest contributor to revenue growth; we will provide segment detail in our annual report."],
                    ["Which segment contributes most to revenue growth next year?", "Can you break the revenue growth down by segment?"])],
       internal=["Consensus sits at $195.1 billion; do not reference consensus on the call."]),
    fq("FQ-013", "Capital deployment and share repurchase", "Enterprise", "EX-CFO",
       "What are your capital deployment priorities, including buybacks?",
       ["Our priorities are unchanged: invest in the business, maintain our dividend, reduce leverage and return excess capital.",
        "We are targeting net leverage of about 3.0 times by the end of fiscal 2027.",
        "We repurchased $2.0 billion of shares in fiscal 2026 and expect a similar amount in 2027."],
       [("Priorities: invest in the business, maintain the dividend, reduce leverage, return excess capital", True),
        ("Net leverage target of about 3.0 times by the end of fiscal 2027", True),
        ("$2.0 billion of repurchases in fiscal 2026 and a similar amount in 2027", True)],
       ["How are you prioritizing uses of cash?", "Will you keep buying back stock?", "What's the plan for free cash flow?",
        "How much repurchase is in the guide?"],
       ["Morgan, how do you balance buybacks against deleveraging?", "Capital allocation priorities for '27?"],
       if_pressed=[("timing of repurchases",
                    ["We expect repurchases to be weighted to the second half of 2027, after our debt maturities in the first half."],
                    ["How will buybacks be phased through the year?", "Are repurchases front-loaded or back-loaded in 2027?"])]),
    fq("FQ-014", "Dividend", "Enterprise", "EX-CFO",
       "What is your dividend policy?",
       ["Our board approved a 4% increase in the quarterly dividend to $0.68 per share.",
        "We remain committed to a growing dividend supported by our cash flow."],
       [("Quarterly dividend of $0.68 per share, up 4%", True), ("Committed to a growing dividend", False)],
       ["Did you raise the dividend?", "What's the payout going to be?", "Any change to dividend policy?", "How committed are you to growing the dividend?"],
       ["Was there a dividend increase this quarter?", "Talk about the dividend raise"],
       if_pressed=[("payout ratio", ["Our target payout ratio remains approximately 35% to 40% of adjusted earnings."],
                    ["What's your target payout ratio?", "How do you think about the dividend payout ratio?"])]),
    fq("FQ-015", "Balance sheet and leverage", "Enterprise", "EX-CFO",
       "Where is leverage today and what is your target?",
       ["Net leverage ended the year at 3.1 times.", "We are targeting approximately 3.0 times by the end of fiscal 2027.",
        "We remain committed to our current credit ratings."],
       [("Net leverage of 3.1 times at year end", True), ("Target of about 3.0 times by the end of fiscal 2027", True),
        ("Committed to current credit ratings", False)],
       ["What's your debt to EBITDA?", "Are you comfortable with the balance sheet?", "When do you get back to your leverage target?",
        "Any concerns about the credit rating?"],
       ["How quickly can you delever?", "Update on net leverage?"],
       if_pressed=[("debt maturities", ["We have $3.5 billion of debt maturing in 2027, which we plan to repay from cash flow."],
                    ["How will you handle the 2027 debt maturities?", "Will you refinance or repay the maturities coming due?"])]),
    fq("FQ-016", "Operating cash flow", "Enterprise", "EX-CFO",
       "How was cash flow in the year?",
       ["We generated $9.1 billion of operating cash flow in fiscal 2026, ahead of our outlook.",
        "The outperformance was driven by working capital improvements in Pharmacy Services.",
        "We expect fiscal 2027 operating cash flow of at least $9 billion."],
       [("Fiscal 2026 operating cash flow of $9.1 billion, ahead of outlook", True),
        ("Driven by working capital in Pharmacy Services", False),
        ("Fiscal 2027 operating cash flow of at least $9 billion", True)],
       ["What was operating cash flow?", "How did cash generation compare to plan?", "What's the cash flow outlook?",
        "Any working capital benefits this year?"],
       ["Strong cash this year - is it repeatable?", "Cash from operations for '27?"],
       if_pressed=[("working capital sustainability",
                    ["About $0.4 billion of the 2026 working capital benefit was timing-related and is not expected to repeat."],
                    ["How much of the working capital benefit was timing?", "Is the cash flow outperformance repeatable next year?"])],
       syn=["What was OCF for the full year?"]),
    fq("FQ-017", "Cost savings program", "Enterprise", "EX-CFO",
       "What progress have you made on your cost savings program?",
       ["We have achieved $1.3 billion of our $2 billion multi-year cost savings target.",
        "Savings came primarily from automation, procurement and organizational simplification.",
        "We expect to deliver the remainder by the end of fiscal 2028, with a portion reinvested in technology and care delivery."],
       [("$1.3 billion of the $2 billion target achieved", True),
        ("Savings from automation, procurement and simplification", False),
        ("Remainder by the end of fiscal 2028, partly reinvested", True)],
       ["How much of the cost program is done?", "Where are you finding efficiencies?", "Is the $2 billion savings target still intact?",
        "Update on productivity initiatives"],
       ["How far along are you on the two billion dollar program?", "What have you delivered on cost savings so far?"],
       if_pressed=[("upside to the target",
                    ["We are focused on delivering the $2 billion; we will update the target if we see opportunities beyond it."],
                    ["Is there upside to the cost savings target?", "Could the savings program exceed two billion dollars?"])],
       internal=["Program office is tracking $2.3 billion of run-rate potential; do not disclose."]),
    fq("FQ-018", "Technology and AI investment", "Enterprise", "EX-CEO",
       "How are you using technology and AI, and what is the return?",
       ["We are investing approximately $1.2 billion in technology in 2027.",
        "Our AI work is focused on prior authorization, member service and pharmacy operations.",
        "AI-assisted prior authorization now completes most eligible requests in under one business day.",
        "These initiatives are an important contributor to our cost program."],
       [("About $1.2 billion of technology investment in 2027", True),
        ("AI focus: prior authorization, member service, pharmacy operations", True),
        ("Most eligible prior authorizations completed in under one business day", True),
        ("Contributes to the cost program", False)],
       ["What are you doing with artificial intelligence?", "How much are you spending on technology?",
        "Is AI showing up in your cost structure?", "How is automation changing operations?"],
       ["Jordan, where is AI actually creating value today?", "Any concrete AI productivity examples?"],
       if_pressed=[("AI governance in clinical decisions",
                    ["Every AI use case goes through our responsible AI review, and clinical decisions remain with licensed clinicians."],
                    ["How do you govern the use of AI in clinical decisions?", "Does AI ever deny a prior authorization on its own?"])]),
    fq("FQ-022", "Fourth-quarter results summary", "Enterprise", "EX-CFO",
       "Can you summarize fourth-quarter results?",
       ["Fourth-quarter revenue was $48.2 billion, up 6.1% year over year, and adjusted EPS was $1.82.",
        "For the full year, revenue was $189.4 billion and adjusted EPS was $7.05, at the high end of our most recent outlook."],
       [("Q4 revenue of $48.2 billion, up 6.1%", True), ("Q4 adjusted EPS of $1.82", True),
        ("Full-year revenue of $189.4 billion and adjusted EPS of $7.05", True), ("At the high end of the most recent outlook", False)],
       ["How did the quarter come in?", "What were Q4 earnings?", "Can you recap the full year?", "Did you beat your outlook?"],
       ["Walk us through the quarter's headline numbers", "Where did full-year EPS end up relative to guidance?"],
       if_pressed=[("items excluded from adjusted EPS",
                    ["Adjusted EPS excludes $0.21 of restructuring charges related to store optimization."],
                    ["What was excluded from adjusted EPS this quarter?", "Were there any one-time items in the quarter?"])]),
    fq("FQ-024", "Cybersecurity and resilience", "Enterprise", "EX-CEO",
       "How are you protecting the business against cyber risk and outages?",
       ["Security and resilience are board-level priorities.",
        "We continue to invest in identity protection, segmentation and recovery testing across our pharmacy and claims platforms.",
        "We test our continuity plans with our largest partners each year."],
       [("Security and resilience are board-level priorities", True),
        ("Investment in identity protection, segmentation and recovery testing", True),
        ("Annual continuity testing with largest partners", False)],
       ["What are you doing about cybersecurity?", "How resilient are your systems after industry outages?",
        "Are you prepared for a ransomware event?", "How do you manage operational risk in claims processing?"],
       ["After the industry incidents, how do you think about cyber preparedness?", "Is there a resilience investment in the plan?"]),
    # ---------------- Health Benefits
    fq("FQ-003", "Medical cost trend and utilization", "Health Benefits", "EX-HB",
       "What are you seeing in medical cost trend and utilization?",
       ["Fourth-quarter medical benefit ratio was 88.9%, consistent with the elevated utilization we described in the third quarter.",
        "Pressure was concentrated in outpatient services and behavioral health.",
        "Our fiscal 2027 pricing and our 87.0% to 87.5% MBR outlook reflect that trend.",
        "We are not assuming any moderation in utilization in our guidance."],
       [("Q4 medical benefit ratio of 88.9%, consistent with third-quarter commentary", True),
        ("Pressure concentrated in outpatient services and behavioral health", True),
        ("2027 MBR outlook of 87.0% to 87.5% reflects the trend", True),
        ("No moderation in utilization assumed", True)],
       ["How did the MBR come in versus your expectations?", "Are you seeing elevated utilization persist?",
        "Talk about cost trends in the medical book", "What drove the medical loss ratio in the fourth quarter?"],
       ["Elena, any change in utilization patterns late in the year?", "Was the 88.9 MBR a surprise or in line with plan?"],
       if_pressed=[
           ("the outpatient versus behavioral split",
            ["Roughly two-thirds of the excess trend was outpatient, mainly ambulatory surgery and outpatient procedures.",
             "The remaining one-third was behavioral health, where we have expanded network access."],
            ["How much of the excess trend was outpatient versus behavioral?", "Can you split the cost pressure between outpatient and behavioral health?"]),
           ("prior-period development and reserves",
            ["Prior-period reserve development in the quarter was favorable, modest and in line with historical patterns.",
             "Days claims payable ended the year at 46.2 days."],
            ["Was there any prior-period development in the quarter?", "Where did days claims payable end the year?"])],
       internal=["Actuarial range for Q1 MBR is 85.8% to 86.4%; do not disclose."],
       multi_page=True, syn=["How did MLR come in for the quarter?", "What is driving the medical cost ratio?"]),
    fq("FQ-004", "Medicare Advantage star ratings", "Health Benefits", "EX-HB",
       "How did your Medicare Advantage star ratings come in and what is the financial impact?",
       ["For payment year 2027, 72% of our Medicare Advantage members are in plans rated four stars or higher, up from 61% a year ago.",
        "The improvement is fully reflected in our 2027 guidance.",
        "We continue to invest in clinical quality and member experience to sustain that performance."],
       [("72% of Medicare Advantage members in plans rated four stars or higher, up from 61%", True),
        ("Improvement fully reflected in 2027 guidance", True),
        ("Continued investment in clinical quality and member experience", False)],
       ["What percentage of Medicare Advantage members are in four star plans?", "Can you update us on star ratings?",
        "How much do the star ratings help 2027?", "Did your quality bonus position improve?"],
       ["Where did you land on stars for payment year 2027?", "Is the stars tailwind in the guide?"],
       if_pressed=[("the next ratings cycle",
                    ["Our operational measures for the next ratings cycle are tracking ahead of last year; we will update you when ratings are published in October."],
                    ["Are you tracking to hold your star ratings in the next cycle?", "What's your early read on the next ratings cycle?"])],
       syn=["How many MA lives are in four-star plans?"]),
    fq("FQ-005", "Medicare Advantage margin recovery", "Health Benefits", "EX-HB",
       "What is your plan to restore Medicare Advantage margins?",
       ["We are prioritizing margin over membership in Medicare Advantage.",
        "For 2027 we repriced benefits, exited 18 counties and reduced supplemental benefits where they were not sustainable.",
        "We expect Medicare Advantage margins to improve in 2027 and to reach our target range over the next two to three years."],
       [("Margin over membership in Medicare Advantage", True),
        ("Repriced benefits and exited 18 counties for 2027", True),
        ("Margins improve in 2027 and reach the target range in two to three years", True)],
       ["How are you thinking about Medicare Advantage profitability?", "When do you get back to target margins in Medicare?",
        "Did you trade membership for margin in the 2027 bids?", "What actions did you take on benefit design?"],
       ["Is margin recovery in Medicare Advantage a multi-year path?", "Elena, how much margin improvement is in the Medicare Advantage book for '27?"],
       if_pressed=[
           ("the target margin range",
            ["Our target range for Medicare Advantage is a 3% to 5% pre-tax margin over time.",
             "2027 is the first step; we are not providing a specific 2027 Medicare Advantage margin."],
            ["What is the target margin range for Medicare Advantage?", "What pre-tax margin are you ultimately targeting in Medicare Advantage?"]),
           ("the final rate notice",
            ["The final 2027 rate notice was in line with our bid assumptions and is reflected in guidance."],
            ["Was the final rate notice in line with your bids?", "How did the rate notice compare to your bid assumptions?"])],
       internal=["County exits reduce Medicare Advantage membership by about 310,000; confirm with Health Benefits before quoting."],
       multi_page=True),
    fq("FQ-006", "Membership outlook", "Health Benefits", "EX-HB",
       "What is your membership outlook for 2027?",
       ["We ended fiscal 2026 with 26.4 million medical members.",
        "For 2027 we expect total medical membership to be roughly flat.",
        "Growth in commercial and individual exchange is expected to offset a decline in Medicare Advantage from our margin actions."],
       [("26.4 million medical members at year end", True), ("2027 medical membership roughly flat", True),
        ("Commercial and exchange growth offsets the Medicare Advantage decline", True)],
       ["How many members do you expect to have next year?", "What's the enrollment picture for 2027?", "Will total lives grow?",
        "Can you break down membership expectations by product?"],
       ["Any color on medical membership into next year?", "Where did medical membership end the year?"],
       if_pressed=[("Medicare Advantage membership decline",
                    ["We expect Medicare Advantage membership to decline by a mid-single-digit percentage in 2027."],
                    ["How much Medicare Advantage membership do you expect to lose?", "What's the expected decline in Medicare Advantage members next year?"])]),
    fq("FQ-019", "Medicaid", "Health Benefits", "EX-HB",
       "What is your outlook for the Medicaid business?",
       ["Medicaid rates for 2027 are improving and are better aligned with the acuity of our membership following redeterminations.",
        "We expect Medicaid margins to improve modestly in 2027.", "We continue to pursue selected state procurements."],
       [("Rates improving and better aligned with acuity", True), ("Modest Medicaid margin improvement in 2027", True),
        ("Pursuing selected state procurements", False)],
       ["How are Medicaid rates trending?", "Are you through the redetermination impact?", "What's the Medicaid margin outlook?",
        "Any state contract opportunities?"],
       ["Is acuity in Medicaid stabilizing?", "Rate adequacy in Medicaid for next year?"],
       if_pressed=[("rate adequacy",
                    ["About 70% of our Medicaid revenue has received 2027 rates, with a weighted average increase of approximately 5%."],
                    ["How much of your Medicaid book has received new rates?", "What is the average Medicaid rate increase for next year?"])],
       internal=["Two state rate filings are still pending; do not name states."]),
    fq("FQ-020", "Individual exchange business", "Health Benefits", "EX-HB",
       "How is the individual exchange business performing?",
       ["Our individual exchange business grew membership in the 2027 open enrollment period.",
        "The business is priced for the expected risk pool following changes to enhanced subsidies.",
        "We expect the business to remain profitable in 2027."],
       [("Membership grew in 2027 open enrollment", True), ("Priced for the risk pool after subsidy changes", True),
        ("Profitable in 2027", True)],
       ["How did open enrollment go on the exchanges?", "Are you exposed to the subsidy changes?", "Is the ACA book profitable?",
        "What happened with individual market enrollment?"],
       ["Any risk pool deterioration on the exchange business?", "How did ACA open enrollment land?"],
       if_pressed=[("risk pool morbidity",
                    ["Early risk-adjustment data is consistent with our pricing assumptions; we will know more after first-quarter claims run-out."],
                    ["Are you seeing morbidity shift in the exchange risk pool?", "Is the exchange risk pool getting sicker?"])]),
    # ---------------- Pharmacy Services
    fq("FQ-007", "Pharmacy Services selling season", "Pharmacy Services", "EX-PS",
       "How was your PBM selling season and client retention?",
       ["Our 2027 selling season was strong, with a client retention rate of approximately 98%.",
        "Net new business adds roughly 3 million members on January 1.",
        "We now serve about 92 million pharmacy benefit members.",
        "We do not comment on individual client contracts."],
       [("Client retention of about 98%", True), ("About 3 million net new members on January 1", True),
        ("About 92 million pharmacy benefit members", True), ("No comment on individual client contracts", False)],
       ["How did the selling season go?", "What was your retention rate for the PBM?", "Any large wins or losses in pharmacy services?",
        "Give us an update on the 2027 PBM book of business"],
       ["Priya, how did the 2027 selling season shake out?", "Net new PBM lives for January?"],
       if_pressed=[("renewals for the next selling season",
                    ["About 40% of next year's renewals are already complete, with retention consistent with this year."],
                    ["How far along are you on renewals for the next selling season?", "Any early read on next year's selling season?"])],
       internal=["One mid-size regional client (1.1 million lives) is at risk; do not discuss."],
       syn=["What was pharmacy benefit manager client retention?"]),
    fq("FQ-008", "PBM reform and drug pricing policy", "Pharmacy Services", "EX-PS",
       "How are you positioned for PBM reform legislation and drug pricing policy changes?",
       ["We support transparency, and the majority of our clients are already on pass-through or cost-plus pricing models.",
        "Our 2027 guidance does not assume any legislative change.",
        "If reforms are enacted, our model can adapt, because our value comes from lowering net drug cost for clients rather than from any single pricing mechanism."],
       [("Majority of clients on pass-through or cost-plus pricing", True), ("Guidance assumes no legislative change", True),
        ("Model can adapt; value comes from lowering net drug cost", True)],
       ["How exposed are you to drug pricing reform?", "Are you prepared for PBM legislation in Washington?",
        "Talk about the regulatory risk to the pharmacy services model", "Is any PBM reform in your guidance?"],
       ["If Congress moves on PBM transparency, what is the earnings risk?", "How does reform legislation change your PBM model?"],
       if_pressed=[
           ("delinking",
            ["Delinking proposals would change how we are paid, not the value we deliver; we already offer delinked, fee-based arrangements to clients that want them.",
             "About 25% of our commercial clients use a fee-based model today."],
            ["What happens to your economics if delinking passes?", "How many clients already use a delinked fee-based model?"]),
           ("rebate pass-through",
            ["We pass through more than 99% of rebates to clients on average."],
            ["What share of rebates do you pass through to clients?", "How much rebate value do you retain?"])],
       internal=["Government affairs view: committee markup unlikely before Q3; do not speculate on timing."],
       multi_page=True),
    fq("FQ-009", "GLP-1 and specialty drug trend", "Pharmacy Services", "EX-PS",
       "What are you seeing in GLP-1 and specialty pharmacy trend?",
       ["GLP-1 utilization continues to grow.",
        "Our weight management program now covers clients representing 30 million members, combining utilization management with lifestyle support.",
        "In specialty pharmacy, biosimilar adoption reached 65% where we have made a preferred biosimilar available, which is lowering cost for clients."],
       [("GLP-1 utilization continues to grow", False),
        ("Weight management program covers clients representing 30 million members", True),
        ("Biosimilar adoption of 65% where a preferred biosimilar is available", True)],
       ["How are GLP-1s affecting trend?", "What's happening with weight loss drug costs?", "Update on biosimilars?",
        "Is specialty drug spend accelerating?"],
       ["How are clients managing the cost of obesity drugs?", "What's your biosimilar uptake?"],
       if_pressed=[("GLP-1 coverage for weight loss",
                    ["Coverage of GLP-1s for weight loss is a client decision; about half of our commercial clients cover them with utilization management."],
                    ["How many of your clients cover GLP-1s for weight loss?", "Are employers dropping coverage of weight-loss drugs?"])]),
    fq("FQ-025", "340B program exposure", "Pharmacy Services", "EX-PS",
       "What is your exposure to changes in the 340B drug pricing program?",
       ["Our 340B exposure is limited: contract pharmacy services represent less than 2% of Pharmacy Services revenue.",
        "We administer 340B programs for covered entities on a fee basis and do not take margin on drug price spreads.",
        "Our 2027 guidance assumes no change to the program."],
       [("Contract pharmacy services are less than 2% of Pharmacy Services revenue", True),
        ("Fee-based administration with no margin on drug price spreads", True),
        ("Guidance assumes no change to the program", True)],
       ["How big is your 340B business?", "Are you exposed to 340B reform?", "What happens to you if the 340B program changes?",
        "Talk about contract pharmacy and 340B"],
       ["Priya, any risk to Pharmacy Services from 340B changes?", "How material is the 340B contract pharmacy business?"],
       if_pressed=[("manufacturer restrictions on contract pharmacy",
                    ["Manufacturer restrictions on contract pharmacy are reflected in our 2027 run-rate and are not material to guidance."],
                    ["How do manufacturer restrictions on contract pharmacies affect you?", "Are the drugmaker limits on 340B contract pharmacy material?"])],
       internal=["Legal matters involving 340B are handled by the General Counsel; redirect any legal question."]),
    fq("FQ-026", "Medicare Part D redesign", "Pharmacy Services", "EX-PS",
       "How is the Medicare Part D redesign affecting your business?",
       ["The Part D redesign shifted more catastrophic cost to plans and manufacturers, and our 2027 bids reflect that experience.",
        "Our Part D membership is about 5.8 million, and we expect stand-alone Part D margins to improve modestly in 2027.",
        "Pharmacy Services clients have broadly adopted our Part D cost-management programs."],
       [("2027 bids reflect redesign experience", True), ("About 5.8 million Part D members", True),
        ("Stand-alone Part D margins improve modestly in 2027", True), ("Clients adopting Part D cost-management programs", False)],
       ["What's happening in Part D?", "How did the Part D changes affect your bids?", "Are stand-alone drug plans profitable?",
        "Update on Medicare Part D membership"],
       ["How are stand-alone PDP margins trending after the redesign?", "Did the Part D changes hurt profitability?"],
       if_pressed=[("the out-of-pocket cap",
                    ["The annual out-of-pocket cap is fully reflected in our 2027 bids."],
                    ["Is the out-of-pocket cap fully in your bids?", "How does the out-of-pocket cap affect Part D costs?"])]),
    # ---------------- Care Delivery
    fq("FQ-010", "Care Delivery growth and value-based care", "Care Delivery", "EX-CD",
       "How is Care Delivery performing and what is the value-based care outlook?",
       ["Care Delivery grew revenue 14% in fiscal 2026.",
        "We operate 260 clinics and manage about 1.1 million lives in value-based arrangements.",
        "Clinics opened before 2024 are contributing positively, and we expect the segment to reach breakeven on an adjusted operating income basis in 2027."],
       [("Care Delivery revenue growth of 14% in fiscal 2026", True),
        ("260 clinics and about 1.1 million lives in value-based arrangements", True),
        ("Breakeven on an adjusted operating income basis in 2027", True)],
       ["How are the primary care clinics doing?", "When does Care Delivery turn profitable?", "Talk about value-based care progress",
        "What's the clinic growth story?"],
       ["Nia, is breakeven in care delivery still on track?", "How many value-based lives do you manage now?"],
       if_pressed=[("clinic cohort economics",
                    ["Clinic cohorts opened before 2024 generated positive adjusted operating income in fiscal 2026.",
                     "Newer cohorts are tracking to our typical three-to-four-year maturation curve."],
                    ["Are the older clinic cohorts profitable now?", "How long does a new clinic take to mature?"])],
       internal=["Twelve underperforming clinics are under review for consolidation; not announced."],
       syn=["When does Care Delivery reach AOI breakeven?"]),
    # ---------------- Consumer Wellness
    fq("FQ-011", "Store optimization", "Consumer Wellness", "EX-CEO",
       "What is the strategy for Consumer Wellness and the retail store footprint?",
       ["Consumer Wellness delivered same-store sales growth of 3.2% in the fourth quarter.",
        "We plan to close approximately 150 stores in 2027, primarily in markets with overlapping coverage.",
        "We expect to retain the majority of those prescriptions in nearby locations."],
       [("Q4 same-store sales up 3.2%", True), ("About 150 store closures in 2027", True),
        ("Retain the majority of prescriptions in nearby locations", True)],
       ["Are you closing more stores?", "How is the front store business trending?", "What's the retail footprint plan?",
        "How many locations will you shut down next year?"],
       ["Jordan, how should we think about the store base going forward?", "How many stores are you closing in 2027?"],
       if_pressed=[("prescription retention on closures",
                    ["Historically we have retained about 75% of prescriptions from closed stores in nearby locations."],
                    ["What's your script retention assumption on closures?", "What percentage of prescriptions do you keep when a store closes?"])],
       internal=["Closure list is not final; do not confirm specific markets or states."]),
    fq("FQ-012", "Pharmacy reimbursement", "Consumer Wellness", "EX-CFO",
       "How are pharmacy reimbursement rates affecting margins?",
       ["Reimbursement pressure was in line with our expectations in fiscal 2026.",
        "Cost-based reimbursement models now cover about 40% of our retail prescriptions.",
        "We expect that share to exceed 60% by the end of 2027, improving earnings visibility."],
       [("Reimbursement pressure in line with expectations", False),
        ("Cost-based models cover about 40% of retail prescriptions", True),
        ("Share to exceed 60% by the end of 2027", True)],
       ["What's going on with reimbursement in retail pharmacy?", "Is script margin pressure easing?",
        "Update on the move to cost-plus reimbursement?", "How much of your retail scripts are on the new model?"],
       ["Any progress on the new pharmacy reimbursement model?", "Are you seeing reimbursement headwinds abate?"],
       if_pressed=[("retail pharmacy margin impact",
                    ["We expect retail pharmacy margins to be stable in 2027 as cost-based models offset reimbursement pressure."],
                    ["Will retail pharmacy margins stabilize next year?", "What's the margin impact of the move to cost-based reimbursement?"])]),
    fq("FQ-021", "Digital engagement", "Consumer Wellness", "EX-CEO",
       "How is your digital engagement strategy progressing?",
       ["We now have 52 million digital users across our app and web properties.",
        "Digital engagement is improving adherence and lowering cost to serve.",
        "In 2027 we are integrating pharmacy, benefits and care navigation into a single experience."],
       [("52 million digital users", True), ("Improving adherence and lowering cost to serve", False),
        ("Single integrated experience in 2027", True)],
       ["How many people use your app?", "What's the digital strategy?", "Is digital engagement improving outcomes?",
        "Talk about the consumer experience"],
       ["Any update on digital users?", "How is the app being used across the businesses?"],
       if_pressed=[("digital monetization",
                    ["Digital is a cost and engagement lever for us; we are not breaking out digital revenue."],
                    ["Do you plan to monetize the app directly?", "Will you disclose digital revenue?"])]),
    fq("FQ-023", "Workforce and pharmacist staffing", "Consumer Wellness", "EX-CEO",
       "How are you managing pharmacist staffing and workforce?",
       ["Pharmacist staffing is stable, and we have reduced vacancy rates by more than half since 2024.",
        "Central fill and automation now handle a growing share of prescription volume, which frees pharmacists to focus on patient care."],
       [("Vacancy rates reduced by more than half since 2024", True), ("Central fill and automation free pharmacists for patient care", True)],
       ["Are you still seeing pharmacist shortages?", "What's happening with labor costs in the stores?", "How are you dealing with staffing?",
        "Is workforce a margin risk?"],
       ["Any update on pharmacy labor?", "Is staffing still a constraint in retail?"]),
    # ---------------- IR redirects (deterministic; never model-selected text beyond the approved redirect)
    fq("FQ-R01", "Redirect: M&A and market rumors", "IR Redirects", "EX-CEO",
       "Are you pursuing acquisitions, divestitures or responding to market rumors?",
       ["As a matter of policy, we do not comment on market rumors or speculation about potential transactions.",
        "Our priorities remain executing on our plan and the capital deployment framework we outlined."],
       [("Do not comment on rumors or potential transactions", True)],
       ["Are you looking to sell the retail business?", "Any interest in acquiring a home health company?",
        "There are reports you're exploring a spin-off - can you comment?", "Would you consider a merger?"],
       ["Is there any truth to the press report about a sale of the clinics?", "Are you in talks to buy a specialty pharmacy?"],
       if_pressed=[("repeated questions", ["We have nothing further to add on that topic today."], [])]),
    fq("FQ-R02", "Redirect: guidance beyond FY2027", "IR Redirects", "EX-CFO",
       "What is your outlook for 2028 and beyond?",
       ["We are providing guidance for fiscal 2027 today.", "We will update our longer-term financial framework at our investor day later this year."],
       [("Guidance only for fiscal 2027", True), ("Longer-term framework at investor day", True)],
       ["What does 2028 EPS look like?", "Can you give us a longer-term growth algorithm?", "Where will margins be in three years?",
        "Is double-digit growth achievable in 2028?"],
       ["Any early view on fiscal 2028?", "What are the long-term EPS growth targets?"],
       if_pressed=[("investor day timing", ["We will share the investor day date when it is set."], [])]),
    fq("FQ-R03", "Redirect: litigation and investigations", "IR Redirects", "EX-CEO",
       "Can you comment on pending litigation or government investigations?",
       ["We do not comment on pending litigation or ongoing regulatory matters beyond what is disclosed in our filings.",
        "Please refer to the legal proceedings section of our annual report."],
       [("Refer to filings; no further comment", True)],
       ["What's the exposure from the opioid lawsuits?", "Can you update us on the DOJ inquiry?", "Will you settle the class action?",
        "How much have you reserved for legal matters?"],
       ["Any update on the federal investigation?", "What's the potential liability from the pending case?"]),
    fq("FQ-R04", "Redirect: individual client contracts", "IR Redirects", "EX-PS",
       "Can you comment on a specific client contract or renewal?",
       ["We do not comment on individual client relationships or contract terms.",
        "What I can say is that our overall retention rate for 2027 was approximately 98%."],
       [("No comment on individual clients", True), ("Overall retention about 98%", True)],
       ["Did you lose the big state employee contract?", "Is the large health plan client renewing with you?",
        "What are the terms of the new Fabrikam contract?", "Can you confirm you won the federal employee account?"],
       ["Was that large regional plan a loss for you?", "Can you comment on the renewal with your largest client?"]),
    fq("FQ-R05", "Redirect: current-quarter trends", "IR Redirects", "EX-CFO",
       "What are you seeing so far in the first quarter?",
       ["We are not going to comment on quarter-to-date results.",
        "Our fiscal 2027 guidance reflects everything we know today, and we will report first-quarter results in the usual course."],
       [("No quarter-to-date commentary", True), ("Guidance reflects what we know today", True)],
       ["How is January tracking?", "Any early read on first-quarter utilization?", "What are you seeing in claims so far this year?",
        "Is Q1 off to a good start?"],
       ["Anything notable in the first few weeks of the year?", "Can you give us a sense of how Q1 is trending?"]),
    fq("FQ-R06", "Redirect: executive succession and personnel", "IR Redirects", "EX-CEO",
       "Can you comment on executive succession or leadership changes?",
       ["Our board conducts robust succession planning as part of its normal governance.",
        "We do not comment on individual personnel matters beyond our public announcements."],
       [("Board-led succession planning; no individual comment", True)],
       ["Are you planning to step down?", "Who is the likely next CEO?", "Is the CFO leaving?", "Any leadership changes coming?"],
       ["Can you address the rumors about management turnover?", "Is there a succession plan announcement coming?"]),
]
SECTION_ORDER = COMPANY["sections"]
FQ.sort(key=lambda f: (SECTION_ORDER.index(f["section"]), f["id"]))
FQ_BY_ID = {f["id"]: f for f in FQ}

IR_RULES = [
    {"id": "RULE-01", "name": "M&A and market rumors", "action": "redirect", "redirect_to": "FQ-R01", "priority": 10,
     "keywords": ["acquire", "acquiring", "acquisition", "merger", "divest", "spin-off", "spin off", "sell the", "sale of", "rumor", "rumors", "press report", "in talks"]},
    {"id": "RULE-02", "name": "Guidance beyond FY2027", "action": "redirect", "redirect_to": "FQ-R02", "priority": 20,
     "keywords": ["2028", "fiscal 2028", "long-term target", "long-term growth", "three years", "growth algorithm", "longer-term", "long-term eps"]},
    {"id": "RULE-03", "name": "Litigation and investigations", "action": "redirect", "redirect_to": "FQ-R03", "priority": 10,
     "keywords": ["lawsuit", "lawsuits", "litigation", "class action", "doj", "investigation", "inquiry", "settle", "liability", "legal matters", "opioid"]},
    {"id": "RULE-04", "name": "Individual client contracts", "action": "redirect", "redirect_to": "FQ-R04", "priority": 30,
     "keywords": ["contract with", "the big", "largest client", "renewing with you", "terms of the", "account?", "state employee", "federal employee", "regional plan", "regional health plan client"]},
    {"id": "RULE-05", "name": "Quarter-to-date commentary", "action": "redirect", "redirect_to": "FQ-R05", "priority": 20,
     "keywords": ["january tracking", "how is january", "so far this year", "first few weeks", "quarter-to-date", "q1 is trending", "q1 off to", "first-quarter utilization", "how is q1"]},
    {"id": "RULE-06", "name": "Executive succession and personnel", "action": "redirect", "redirect_to": "FQ-R06", "priority": 5,
     "keywords": ["step down", "succession", "next ceo", "leaving", "management turnover", "leadership changes"]},
]

SYNONYM_GROUPS = [
    (["MLR", "MBR", "MCR", "medical loss ratio", "medical benefit ratio", "medical benefits ratio", "medical cost ratio", "medical care ratio", "loss ratio", "benefit ratio"],
     "Medical cost ratio family; the collateral uses 'medical benefit ratio (MBR)'."),
    (["AOI", "adjusted operating income"], "Profit measure used for segment breakeven."),
    (["PBM", "pharmacy benefit manager", "pharmacy benefits manager", "pharmacy benefit management"], "The Pharmacy Services segment's core business."),
    (["MA", "Medicare Advantage"], "Short token 'MA' is noisy; keep the rule but watch precision in evaluation."),
    (["stars", "star ratings", "star rating", "star scores", "quality ratings"], "Medicare Advantage quality ratings."),
    (["GLP-1", "GLP1", "GLP-1s", "weight-loss drugs", "weight loss drugs", "obesity drugs", "anti-obesity medications"], "Drug class."),
    (["340B", "340B program", "340B drug pricing program"], "Federal drug discount program."),
    (["DCP", "days claims payable", "days in claims payable"], "Reserve adequacy measure."),
    (["EPS", "earnings per share"], "Includes 'adjusted EPS'."),
    (["OCF", "operating cash flow", "cash from operations", "cash flow from operations"], "Cash measure."),
    (["PDP", "prescription drug plan", "stand-alone Part D", "standalone Part D"], "Medicare Part D product."),
    (["ACA", "individual exchange", "exchange business", "marketplace"], "Individual market product."),
    (["buyback", "buybacks", "share repurchase", "share repurchases", "repurchases", "stock buyback"], "Capital return."),
    (["same-store sales", "comparable sales", "comps", "SSS"], "Retail growth measure."),
    (["prior auth", "prior authorization", "prior authorizations"], "Utilization management process."),
    (["leverage", "net leverage", "debt to EBITDA"], "Balance sheet measure."),
    (["scripts", "prescriptions", "Rx"], "Pharmacy volume."),
    (["utilization", "utilisation"], "Spelling variants."),
]

REMINDERS = [
    ("REM-01", "Medicaid", ["medicaid", "redetermination", "redeterminations", "state rates"], "info",
     "2027 Medicaid rates improving and better aligned with acuity; modest margin improvement. Do not name individual states.", ["FQ-019"]),
    ("REM-02", "340B", ["340b", "contract pharmacy", "contract pharmacies"], "caution",
     "340B exposure is limited (< 2% of Pharmacy Services revenue), fee-based, and guidance assumes no program change. Legal questions: use the litigation redirect.", ["FQ-025"]),
    ("REM-03", "GLP-1", ["glp-1", "glp1", "glp-1s", "weight loss", "weight-loss", "obesity"], "info",
     "Weight management program covers clients representing 30 million members; coverage for weight loss is a client decision.", ["FQ-009"]),
    ("REM-04", "Star ratings", ["stars", "star ratings", "star rating"], "info",
     "Payment year 2027: 72% of MA members in four-star-or-better plans (from 61%); fully in guidance.", ["FQ-004"]),
    ("REM-05", "Guidance discipline", ["guidance", "guide", "outlook"], "caution",
     "Reaffirm only the ranges in the release: adjusted EPS $7.40 to $7.60, revenue at least $196 billion, operating cash flow at least $9 billion.", ["FQ-001", "FQ-002", "FQ-016"]),
    ("REM-06", "PBM reform", ["delinking", "pbm reform", "rebate", "rebates", "transparency"], "caution",
     "Guidance assumes no legislative change; majority of clients on pass-through or cost-plus; do not speculate on legislative timing.", ["FQ-008"]),
    ("REM-07", "Store closures", ["store closures", "closing stores", "closures", "store base"], "caution",
     "About 150 closures in 2027; do not confirm specific markets or states.", ["FQ-011"]),
    ("REM-08", "Quiet period", ["january", "quarter-to-date", "first few weeks"], "caution",
     "No quarter-to-date commentary; guidance reflects what we know today.", ["FQ-R05"]),
    ("REM-09", "Client confidentiality", ["client", "clients", "renewal", "renewing"], "caution",
     "Never discuss individual clients or contract terms; overall retention about 98%.", ["FQ-007", "FQ-R04"]),
    ("REM-10", "Medical cost ratio", ["mlr", "mbr", "mcr", "medical cost ratio", "loss ratio", "medical benefit ratio"], "info",
     "Q4 MBR 88.9%; FY2027 outlook 87.0% to 87.5%; no moderation in utilization assumed.", ["FQ-003"]),
]

# --------------------------------------------------------------------------------------
# Practice answer material: per key point (paraphrase, vague-or-None, contradiction-or-None)
# --------------------------------------------------------------------------------------
PRACTICE = {
    "FQ-001": [("For 2027 we're guiding adjusted EPS between $7.40 and $7.60.", "We gave an adjusted EPS range for 2027 that we feel good about.", None),
               ("That's growth of 5% to 8% off the $7.05 we delivered this year.", "That's solid growth off this year's base.", None),
               ("The plan assumes an MBR of 87.0% to 87.5%.", "It assumes the benefit ratio improves from this year.", None),
               ("And it bakes in roughly $2.0 billion of buybacks.", "It also includes share repurchases.", None),
               ("We think that's a prudent range given where utilization is.", None, None)],
    "FQ-003": [("The fourth-quarter MBR came in at 88.9%, which is what we signalled on the third-quarter call.", "The fourth-quarter MBR was elevated, as we signalled last quarter.", None),
               ("Most of the pressure was outpatient and behavioral health.", "Pressure was in a couple of service categories.", None),
               ("Our 87.0% to 87.5% outlook for 2027 and our pricing already reflect that trend.", "Our 2027 outlook reflects that trend.", None),
               ("We haven't assumed utilization moderates.", "We've been careful on utilization.", "We do assume utilization moderates in the second half of 2027.")],
    "FQ-004": [("72% of our MA members are now in four-star-or-better plans for payment year 2027, compared with 61% last year.", "Most of our MA members are now in highly rated plans, a big improvement.", None),
               ("All of that is in our 2027 guidance.", "Some of that helps next year.", None),
               ("We keep investing in quality and member experience to hold that.", None, None)],
    "FQ-006": [("We closed the year with 26.4 million medical members.", "We closed the year with a little over 26 million medical members.", None),
               ("We expect membership to be about flat in 2027.", "Membership will move around a bit next year.", "We expect membership to grow meaningfully in 2027."),
               ("Gains in commercial and the exchanges should offset fewer Medicare Advantage members after our margin actions.", "Some products grow and some shrink.", None)],
    "FQ-007": [("We retained about 98% of our clients this selling season.", "Retention was very high.", None),
               ("Net new business brings on roughly 3 million members on January 1.", "We have net new members starting January 1.", None),
               ("That takes us to about 92 million PBM members.", "We serve a very large PBM membership.", None),
               ("We won't get into individual client contracts.", None, None)],
    "FQ-010": [("Care Delivery revenue was up 14% this year.", "Care Delivery revenue grew double digits.", None),
               ("We run 260 clinics and manage roughly 1.1 million value-based lives.", "We have a large clinic footprint and a growing value-based population.", None),
               ("We expect the segment to break even on adjusted operating income in 2027.", "We expect the segment to improve profitability.", "We expect the segment to break even in 2029.")],
    "FQ-011": [("Same-store sales grew 3.2% in the fourth quarter.", "Same-store sales grew in the quarter.", None),
               ("We'll close about 150 stores in 2027, mostly where we have overlapping coverage.", "We'll close some stores next year.", None),
               ("We expect to keep most of those prescriptions at nearby stores.", "We hope to keep some of those prescriptions.", None)],
    "FQ-012": [("Reimbursement pressure played out as we expected.", None, None),
               ("About 40% of our retail scripts are now on cost-based reimbursement.", "A meaningful share of scripts are on cost-based models.", None),
               ("We expect to be above 60% by the end of 2027.", "We expect that share to keep rising.", None)],
    "FQ-013": [("Priorities haven't changed: reinvest, protect the dividend, delever and return what's left.", "Our capital priorities are the same.", None),
               ("We're working toward about 3.0 times leverage by the end of 2027.", "We want leverage lower.", None),
               ("We bought back $2.0 billion of stock this year and plan about the same in 2027.", "We'll keep buying back stock.", None)],
    "FQ-014": [("The board raised the quarterly dividend 4% to $0.68 a share.", "The board raised the dividend.", None),
               ("We're committed to growing it over time.", None, None)],
    "FQ-015": [("We ended the year at 3.1 times net leverage.", "Leverage ended the year a bit above target.", None),
               ("We're targeting roughly 3.0 times by the end of fiscal 2027.", "We'll get it down over time.", None),
               ("We're committed to our ratings.", None, None)],
    "FQ-016": [("Cash from operations was $9.1 billion, better than we guided.", "Cash flow beat our outlook.", None),
               ("Working capital in Pharmacy Services drove the upside.", None, None),
               ("For 2027 we expect at least $9 billion.", "We expect strong cash flow again next year.", None)],
    "FQ-017": [("We've delivered $1.3 billion of the $2 billion program so far.", "We're well along on the savings program.", None),
               ("Mostly automation, procurement and simplifying the organization.", None, None),
               ("The rest comes by the end of fiscal 2028, and we'll reinvest some of it.", "The rest comes over the next couple of years.", None)],
    "FQ-022": [("Revenue in the quarter was $48.2 billion, up 6.1%.", "Revenue grew in the quarter.", None),
               ("Adjusted EPS was $1.82.", "Adjusted EPS was solid.", None),
               ("For the year, $189.4 billion of revenue and $7.05 of adjusted EPS.", "Full-year results were strong.", None),
               ("That's the high end of our latest outlook.", None, None)],
    "FQ-025": [("340B contract pharmacy is under 2% of Pharmacy Services revenue.", "340B is a small part of the business.", None),
               ("We're paid a fee to administer it; we don't make money on the spread.", "Our role is mainly administrative.", None),
               ("Guidance assumes the program stays as is.", "We're watching policy closely.", None)],
}
SPOKEN_OVERRIDE = {  # voice transcripts with spoken numbers (tests figure normalisation)
    ("FQ-003", 0): "So the fourth quarter MBR came in at eighty-eight point nine percent, which is, um, what we signalled on the third quarter call.",
}

ABSTAIN = ["What is your international expansion strategy in Europe?", "Can you comment on your sustainability and carbon targets?",
           "How much are you spending on sports sponsorships?", "What do you think about the new accounting standard for leases?",
           "Are you planning to launch a cryptocurrency payment option?", "What's the outlook for your veterinary pharmacy business?",
           "Do you plan to enter the dental insurance market in Latin America?", "What's your view on the housing market?",
           "How many patents do you hold in drone delivery?", "Are you considering a stock split?"]

SYNONYM_EVAL = [  # (question, expected block, synonym exercised)
    ("Was the fourth-quarter MCR in line with your expectations?", "FQ-003", "MCR"),
    ("What pushed the loss ratio up in Q4?", "FQ-003", "loss ratio"),
    ("Where did DCP end the year?", "FQ-003-P2", "DCP"),
    ("What's the 2027 earnings per share guidance range?", "FQ-001", "earnings per share"),
    ("Did Medicare Advantage star scores improve for payment year 2027?", "FQ-004", "star scores"),
    ("How are weight-loss drugs affecting pharmacy trend?", "FQ-009", "weight-loss drugs"),
    ("What was pharmacy benefit manager retention in the selling season?", "FQ-007", "pharmacy benefit manager"),
    ("When does the clinic business reach AOI breakeven?", "FQ-010", "AOI"),
    ("How are PDP margins trending?", "FQ-026", "PDP"),
    ("What was cash from operations for the year?", "FQ-016", "cash from operations"),
    ("How are comps trending in the stores?", "FQ-011", "comps"),
    ("Is the PBM ready for transparency legislation?", "FQ-008", "PBM"),
]

MULTI_PART = [  # list of (part text, expected id, acceptable ids)
    [("first, how much buyback is assumed in the guide", "FQ-013", []), ("second, does that change your path to three times leverage", "FQ-015", ["FQ-013"])],
    [("on medical cost, was the 88.9 in line with plan", "FQ-003", []), ("how much of the excess trend was outpatient versus behavioral", "FQ-003-P1", ["FQ-003"])],
    [("Priya, how did the selling season go", "FQ-007", []), ("separately, how exposed are you to 340B changes", "FQ-025", [])],
    [("could you give us the Q4 revenue and EPS", "FQ-022", []), ("then talk about the dividend increase", "FQ-014", [])],
    [("Jordan, how many stores are you closing next year", "FQ-011", []), ("what's happening with digital users", "FQ-021", [])],
    [("how are Medicaid rates trending for 2027", "FQ-019", []), ("is the exchange business still profitable", "FQ-020", [])],
    [("first, how are GLP-1s affecting trend", "FQ-009", []), ("second, is any PBM reform in your guidance", "FQ-008", [])],
    [("can you comment on the press report about a sale of the clinics", "FQ-R01", []), ("is breakeven in Care Delivery still on track", "FQ-010", [])],
    [("Morgan, what's the operating cash flow outlook", "FQ-016", []), ("how much of the cost savings program is done", "FQ-017", []),
     ("are you still targeting about 3.0 times leverage", "FQ-015", [])],
]
MULTI_PART_WRAPPERS = ["Thanks for taking the question. {}?", "Great, thank you. Two quick ones - {}?", "Hi, good morning. {}?",
                       "Appreciate it. {}?", "Thanks. A couple from me: {}?"]


# --------------------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------------------
FIG_RE = re.compile(r"(?<![A-Za-z0-9.$])(\$?)(\d+(?:\.\d+)?)(\s?(?:%|x\b|times\b|billion\b|million\b|days\b))?")


def figures(text: str) -> list[dict]:
    out = []
    for m in FIG_RE.finditer(text):
        dollar, num, suffix = m.group(1), m.group(2), (m.group(3) or "").strip()
        v = float(num)
        if not dollar and not suffix and v.is_integer() and 1900 <= v <= 2100:
            continue  # a year, not a figure
        unit = {"%": "percent", "x": "times", "times": "times", "billion": "billion", "million": "million", "days": "days"}.get(suffix, "count")
        if dollar:
            unit = "usd_billion" if suffix == "billion" else "usd"
        out.append({"text": m.group(0).strip(), "number": num, "value": v, "unit": unit})
    return out


def child_id(fid: str, i: int) -> str:
    return f"{fid}-P{i}"


def rule_hit(q: str):
    ql = q.lower()
    hits = sorted([r for r in IR_RULES if any(k in ql for k in r["keywords"])], key=lambda r: r["priority"])
    return hits[0]["redirect_to"] if hits else None


# --------------------------------------------------------------------------------------
# PDF layout + Document-Intelligence-shaped structure
# --------------------------------------------------------------------------------------
PAGE_W, PAGE_H = landscape(letter)  # 792 x 612 pt (11 x 8.5 in)
MARGIN = 54
TEXT_W = PAGE_W - 2 * MARGIN


def poly(x, y_top, w, h):
    """reportlab points (x from left, y_top = distance from top) -> DI polygon in inches."""
    r = lambda v: round(v / 72.0, 4)  # noqa: E731
    return [r(x), r(y_top), r(x + w), r(y_top), r(x + w), r(y_top + h), r(x), r(y_top + h)]


class Layout:
    """Collects paragraphs with bounding boxes while drawing, in DI 'prebuilt-layout' shape (inches, top-left origin)."""

    def __init__(self):
        self.content, self.paragraphs, self.styles, self.pages = [], [], [], []
        self.offset = 0
        self.page_spans = {}

    def add(self, page, text, x, y_top, w, h, role=None, block_id=None, kind=None, internal=False):
        off = self.offset
        self.content.append(text)
        self.offset += len(text) + 1
        p = {"content": text, "boundingRegions": [{"pageNumber": page, "polygon": poly(x, y_top, w, h)}],
             "spans": [{"offset": off, "length": len(text)}]}
        if role:
            p["role"] = role
        p["podium"] = {"block_id": block_id, "kind": kind, "internal": internal}
        self.paragraphs.append(p)
        self.page_spans.setdefault(page, [off, off])[1] = off + len(text)
        if internal:
            self.styles.append({"backgroundColor": GREY, "confidence": 1.0, "spans": [{"offset": off, "length": len(text)}]})
        return len(self.paragraphs) - 1


class Writer:
    def __init__(self, path, layout):
        self.c = canvas.Canvas(path, pagesize=(PAGE_W, PAGE_H), invariant=1)
        self.c.setTitle("Contoso Health 4Q FY2026 Earnings Call Focus Questions (synthetic demo data)")
        self.c.setAuthor("Investor Relations (fictional)")
        self.c.setSubject("Synthetic demo data for Podium. Not real company information.")
        self.L = layout
        self.page = 0
        self.y = 0
        self._footer = []

    def new_page(self, kind, header=True):
        if self.page:
            self.c.showPage()
        self.page += 1
        self.L.pages.append({"pageNumber": self.page, "width": 11.0, "height": 8.5, "unit": "inch", "podium_kind": kind})
        self.y = MARGIN
        if header:
            t = "Return to Index"
            w = stringWidth(t, "Helvetica", 9)
            x = PAGE_W - MARGIN - w
            self.c.setFont("Helvetica", 9)
            self.c.setFillColor(HexColor("#0078D4"))
            self.c.drawString(x, PAGE_H - 30, t)
            self.c.linkRect("", "index", (x, PAGE_H - 33, x + w, PAGE_H - 20), relative=0, thickness=0)
            self.L.add(self.page, t, x, 20, w, 13, role="pageHeader")
            self.c.setFillColor(HexColor("#000000"))
        foot = "\u00a92026 Contoso Health (fictional). Synthetic demo data."
        pn = f"Page {self.page}"
        self.c.setFont("Helvetica", 8)
        self.c.setFillColor(HexColor("#555555"))
        self.c.drawString(MARGIN, 24, foot)
        self.c.drawRightString(PAGE_W - MARGIN, 24, pn)
        self.c.setFillColor(HexColor("#000000"))
        self._footer = [(foot, MARGIN, stringWidth(foot, "Helvetica", 8), "pageFooter"),
                        (pn, PAGE_W - MARGIN - stringWidth(pn, "Helvetica", 8), stringWidth(pn, "Helvetica", 8), "pageNumber")]

    def end_page(self):
        for t, x, w, role in self._footer:
            self.L.add(self.page, t, x, PAGE_H - 24 - 8, w, 10, role=role)

    def text(self, s, font="Helvetica", size=12, indent=0, gap=4, role=None, block_id=None, kind=None, internal=False,
             color="#000000", width=None, x0=None):
        x = (x0 if x0 is not None else MARGIN) + indent
        w = width or (TEXT_W - indent)
        lines = simpleSplit(s, font, size, w)
        lh = size * 1.25
        h = lh * len(lines)
        maxw = max(stringWidth(ln, font, size) for ln in lines)
        if internal:
            self.c.setFillColor(HexColor(GREY))
            self.c.rect(x - 3, PAGE_H - self.y - h - 2, maxw + 6, h + 3, stroke=0, fill=1)
        self.c.setFillColor(HexColor(color))
        self.c.setFont(font, size)
        for i, line in enumerate(lines):
            self.c.drawString(x, PAGE_H - self.y - size - i * lh, line)
        self.c.setFillColor(HexColor("#000000"))
        idx = self.L.add(self.page, s, x, self.y, maxw, h, role=role, block_id=block_id, kind=kind, internal=internal)
        self.y += h + gap
        assert self.y < PAGE_H - 40, f"page {self.page} overflow"
        return idx


def plan_pages():
    """Assign page numbers before drawing so the index and placemats can reference them."""
    page = 2  # cover, index
    placemat_pages, fq_pages = {}, {}
    for pm in PLACEMATS:
        page += 1
        placemat_pages[pm[0]] = page
    for f in FQ:
        page += 1
        fq_pages[f["id"]] = [page, page + 1] if f["multi_page"] else [page]
        if f["multi_page"]:
            page += 1
    return placemat_pages, fq_pages, page


def build_pdf(path):
    L = Layout()
    W = Writer(path, L)
    pm_pages, fq_pages, total = plan_pages()
    ground = []

    # cover
    W.new_page("cover", header=False)
    W.y = 150
    W.text("Contoso Health", "Helvetica-Bold", 30, role="title", gap=10, color="#0B1F3A")
    W.text("4Q FY2026 Earnings Call Focus Questions", "Helvetica-Bold", 22, gap=8, color="#0B1F3A")
    W.text("Investor Relations \u2014 Confidential (synthetic demo data)", "Helvetica", 16, gap=40)
    W.text("Note: Text in grey highlight is internal only.", "Helvetica-Oblique", 12, gap=6)
    W.text("[Internal] Example: internal-only text looks like this. It is never shown to executives on screen and never sent to a model.",
           "Helvetica", 11, internal=True, kind="legend", gap=8)
    W.text("All company names, people and figures in this document are fictional.", "Helvetica", 11, gap=4)
    W.end_page()

    # index
    W.new_page("index", header=False)
    W.c.bookmarkPage("index")
    W.c.addOutlineEntry("Index", "index", level=0)
    W.text("Index", "Helvetica-Bold", 20, role="title", gap=8, color="#0B1F3A")
    col_w = TEXT_W / 2 - 10
    start_y = W.y
    entries = [("Executive placemats", None, None)] + [(f"Placemat \u2014 {EXEC[o]['label']}", pm, pm_pages[pm]) for pm, o, *_ in PLACEMATS]
    sec = None
    for f in FQ:
        if f["section"] != sec:
            sec = f["section"]
            entries.append((sec, None, None))
        entries.append((f"{f['id']}  {f['topic']}", f["id"], fq_pages[f["id"]][0]))
    half = (len(entries) + 1) // 2
    for col, chunk in enumerate([entries[:half], entries[half:]]):
        W.y = start_y
        x0 = MARGIN + col * (col_w + 20)
        for label, ref, pg in chunk:
            if ref is None:
                W.text(label, "Helvetica-Bold", 10.5, gap=2, x0=x0, width=col_w, role="sectionHeading", color="#0078D4")
            else:
                yb = W.y
                W.text(f"{label} .... {pg}", "Helvetica", 9.5, gap=1.5, x0=x0 + 8, width=col_w - 8)
                W.c.linkRect("", f"p{pg}", (x0, PAGE_H - yb - 12, x0 + col_w, PAGE_H - yb), relative=0, thickness=0)
    W.end_page()

    # placemats
    for pm, owner, title, msgs in PLACEMATS:
        W.new_page("placemat")
        W.c.bookmarkPage(f"p{W.page}")
        W.c.addOutlineEntry(f"Placemat {EXEC[owner]['label']}", f"p{W.page}", level=0)
        first = W.text(f"Executive placemat \u2014 {EXEC[owner]['label']}", "Helvetica-Bold", 20, role="title", block_id=pm, kind="placemat", color="#0B1F3A")
        W.text(title, "Helvetica", 13, block_id=pm, kind="placemat", gap=10)
        W.text("Key messages", "Helvetica-Bold", 13, role="sectionHeading", block_id=pm, kind="placemat")
        for m in msgs:
            W.text("\u2022 " + m, "Helvetica", 12, indent=12, block_id=pm, kind="placemat")
        W.y += 8
        W.text("Topics (see detail page)", "Helvetica-Bold", 13, role="sectionHeading", block_id=pm, kind="placemat")
        links = []
        for f in FQ:
            if f["owner"] != owner:
                continue
            pg = fq_pages[f["id"]][0]
            yb = W.y
            W.text(f"{f['id']}  {f['topic']} \u2014 {f['kps'][0][0]} (p. {pg})", "Helvetica", 10.5, indent=12, gap=2, block_id=pm, kind="placemat")
            W.c.linkRect("", f"p{pg}", (MARGIN, PAGE_H - yb - 14, PAGE_W - MARGIN, PAGE_H - yb), relative=0, thickness=0)
            links.append({"focus_question_id": f["id"], "page": pg})
        ground.append({"block_id": pm, "kind": "placemat", "executive_id": owner, "pages": [W.page], "links": links,
                       "paragraph_indexes": list(range(first, len(L.paragraphs)))})
        W.end_page()

    # focus questions
    for f in FQ:
        pages = fq_pages[f["id"]]
        e = EXEC[f["owner"]]
        n = len(pages)
        main_ids, internal_ids, children = [], [], []

        def heading(part):
            suffix = f" ({part} of {n})" if n > 1 else ""
            main_ids.append(W.text(f"{f['id']} \u00b7 {f['topic']}{suffix}", "Helvetica-Bold", 18, role="sectionHeading",
                                   block_id=f["id"], kind="focus_question", color="#0B1F3A"))
            main_ids.append(W.text(f"Section: {f['section']}", "Helvetica", 10, block_id=f["id"], kind="focus_question", color="#555555", gap=6))

        def internal_lines():
            for note in f["internal"]:
                internal_ids.append(W.text("[Internal] " + note, "Helvetica", 11, indent=12, internal=True, block_id=f["id"], kind="internal", gap=6))

        def pressed():
            for ci, (trigger, bullets, _qs) in enumerate(f["if_pressed"], 1):
                cid = child_id(f["id"], ci)
                ids = [W.text(f"If pressed on {trigger}:", "Helvetica-Bold", 12, block_id=cid, kind="if_pressed", gap=3)]
                for b in bullets:
                    ids.append(W.text("\u2022 " + b, "Helvetica", 12, indent=12, block_id=cid, kind="if_pressed"))
                W.y += 4
                children.append({"block_id": cid, "parent_id": f["id"], "kind": "if_pressed", "pages": [W.page], "paragraph_indexes": ids})

        W.new_page("focus_question")
        W.c.bookmarkPage(f"p{W.page}")
        W.c.addOutlineEntry(f"{f['id']} {f['topic']}", f"p{W.page}", level=0)
        heading(1)
        main_ids.append(W.text(f"Speaker: {e['label']}", "Helvetica-Bold", 12, block_id=f["id"], kind="focus_question", color="#0078D4"))
        main_ids.append(W.text(f"Q: {f['canonical']}", "Helvetica-Oblique", 13, block_id=f["id"], kind="focus_question", gap=8))
        main_ids.append(W.text("Approved answer", "Helvetica-Bold", 12, block_id=f["id"], kind="focus_question", gap=3))
        for b in f["answer"]:
            main_ids.append(W.text("\u2022 " + b, "Helvetica", 12, indent=12, block_id=f["id"], kind="focus_question"))
        W.y += 6
        if n == 1:
            internal_lines()
            pressed()
            W.end_page()
        else:
            W.text("Continued on next page", "Helvetica-Oblique", 10, color="#555555")
            W.end_page()
            W.new_page("focus_question")
            W.c.bookmarkPage(f"p{W.page}")
            heading(2)
            pressed()
            internal_lines()
            W.end_page()
        ground.append({"block_id": f["id"], "kind": "redirect" if f["section"] == "IR Redirects" else "focus_question", "pages": pages,
                       "paragraph_indexes": main_ids, "internal_paragraph_indexes": internal_ids,
                       "placemat_ref": EXEC[f["owner"]]["placemat_id"]})
        ground.extend(children)

    W.c.save()
    assert W.page == total, (W.page, total)
    for p in L.pages:
        s = L.page_spans.get(p["pageNumber"])
        p["spans"] = [{"offset": s[0], "length": s[1] - s[0]}] if s else []
    layout = {
        "_note": "Synthetic stand-in for an Azure Document Intelligence prebuilt-layout result of focus_questions.pdf. "
                 "Units are inches, origin top-left. 'styles' marks grey-highlighted (internal-only) spans. "
                 "Fields under 'podium' and 'podium_ground_truth' are labels for tests and evaluation; the real "
                 "service does not return them and the chunker must not depend on them.",
        "modelId": "prebuilt-layout", "apiVersion": "synthetic",
        "content": "\n".join(L.content), "pages": L.pages, "paragraphs": L.paragraphs, "styles": L.styles,
        "podium_ground_truth": {"blocks": ground},
    }
    return fq_pages, pm_pages, total, layout


# --------------------------------------------------------------------------------------
# Live simulation script
# --------------------------------------------------------------------------------------
def build_live_script():
    A = {p["id"]: p for p in PERSONAS}

    def op_intro(an):
        return ("operator", "OPERATOR", f"Our next question comes from {A[an]['name']} with {A[an]['firm']}. Your line is open.", [], None)

    def q(an, text, parts, follow_up_of=None, reminders=(), markers=()):
        return ("analyst", an, text, list(markers), {"is_question": True, "parts": [
            {"text": t, "expected_id": e, "acceptable_ids": list(acc)} for t, e, acc in parts],
            "follow_up_of": follow_up_of, "reminders": list(reminders)})

    def ex(eid, text, markers=()):
        return ("executive", eid, text, list(markers), None)

    sim_a = [
        ("operator", "OPERATOR", "Good morning and welcome to the Contoso Health fourth-quarter fiscal 2026 earnings call. We will now begin the question-and-answer session.", [], None),
        ex("EX-IR", "Thank you, operator. We ask that you limit yourself to one question and one follow-up."),
        op_intro("AN-1"),
        q("AN-1", "Thanks for taking my question. Morgan, could you unpack the assumptions behind the seven-forty to seven-sixty EPS range, specifically what you've assumed for the MBR and for buybacks?",
          [("could you unpack the assumptions behind the seven-forty to seven-sixty EPS range, specifically what you've assumed for the MBR and for buybacks", "FQ-001", [])],
          reminders=["REM-10"]),
        ex("EX-CFO", "Thanks, Avery. We're guiding to seven forty to seven sixty, which is five to eight percent growth. The range assumes an MBR of eighty-seven to eighty-seven and a half percent and about two billion dollars of repurchases."),
        q("AN-1", "That's helpful. And what gets you to the top end versus the bottom end of the range?",
          [("what gets you to the top end versus the bottom end of the range", "FQ-001-P1", ["FQ-001"])], follow_up_of="Q1"),
        ex("EX-CFO", "The top end assumes utilization in line with our pricing and full delivery of cost savings; the bottom end assumes utilization stays at fourth-quarter levels."),
        q("AN-1", "And just to clarify, how much of that lands in the first half?",
          [("how much of that lands in the first half", "FQ-001-P2", ["FQ-001"])], follow_up_of="Q2"),
        ex("EX-CFO", "About fifty-five percent in the first half, consistent with normal seasonality."),
        op_intro("AN-2"),
        q("AN-2", "Hi, good morning. Two on medical cost. First, the 88.9 MBR in the quarter - is that the same outpatient and behavioral pressure you flagged in Q3? And second, how much of the excess trend was outpatient versus behavioral?",
          [("the 88.9 MBR in the quarter - is that the same outpatient and behavioral pressure you flagged in Q3", "FQ-003", []),
           ("how much of the excess trend was outpatient versus behavioral", "FQ-003-P1", ["FQ-003"])], reminders=["REM-10"]),
        ex("EX-HB", "Thanks, Taylor. Yes, the fourth-quarter MBR of 88.9 percent was consistent with what we described in the third quarter -"),
        ("analyst", "AN-2", "Sorry - go ahead.", ["crosstalk"], {"is_question": False, "parts": [], "follow_up_of": None, "reminders": []}),
        ex("EX-HB", "- and roughly two-thirds of the excess was outpatient, one-third behavioral health. Our 2027 pricing assumes no moderation.", ["crosstalk"]),
        op_intro("AN-3"),
        q("AN-3", "Great, thanks. Two quick ones. Priya, how did the selling season shake out on retention and net new lives, and separately, how do the manufacturer restrictions on 340B contract pharmacy affect you?",
          [("Priya, how did the selling season shake out on retention and net new lives", "FQ-007", []),
           ("how do the manufacturer restrictions on 340B contract pharmacy affect you", "FQ-025-P1", ["FQ-025"])],
          reminders=["REM-02"]),
        ex("EX-PS", "Retention was about ninety-eight percent with roughly three million net new members on January first. On 340B, the restrictions are in our run-rate and not material."),
        op_intro("AN-5"),
        q("AN-5", "[line noise] Hey, good morning everyone. On Medicaid - how much of the book has received new rates for next year, and is acuity stabilizing?",
          [("On Medicaid - how much of the book has received new rates for next year", "FQ-019-P1", ["FQ-019"]),
           ("is acuity stabilizing", "FQ-019", [])], reminders=["REM-01"], markers=["noise"]),
        ex("EX-HB", "About seventy percent of our Medicaid revenue has received 2027 rates, and rates are now better aligned with acuity."),
        op_intro("AN-4"),
        q("AN-4", "Thanks, and congratulations on the year. Where did you land on star ratings for payment year 2027, and how much of that tailwind is in the guide?",
          [("Where did you land on star ratings for payment year 2027, and how much of that tailwind is in the guide", "FQ-004", [])],
          reminders=["REM-04"]),
        ex("EX-HB", "Seventy-two percent of our Medicare Advantage members are in four-star-or-better plans, and that is fully in guidance."),
        q("AN-4", "And on Medicare Advantage margins, what target range are you working toward?",
          [("on Medicare Advantage margins, what target range are you working toward", "FQ-005-P1", ["FQ-005"])], follow_up_of="Q7"),
        ex("EX-HB", "Our target is a three to five percent pre-tax margin over time; 2027 is the first step."),
        ("operator", "OPERATOR", "That concludes the question-and-answer session. I'll turn the call back to management.", [], None),
    ]
    sim_b = [
        ("operator", "OPERATOR", "Welcome back. We will continue with questions.", [], None),
        op_intro("AN-4"),
        q("AN-4", "There's a press report this morning that you're exploring a sale of the clinic business - can you comment on that?",
          [("There's a press report this morning that you're exploring a sale of the clinic business - can you comment on that", "FQ-R01", [])]),
        ex("EX-CEO", "As a matter of policy we don't comment on market rumors or speculation about potential transactions."),
        q("AN-4", "Understood. Then on the clinics themselves, is breakeven still on track for 2027?",
          [("on the clinics themselves, is breakeven still on track for 2027", "FQ-010", [])], follow_up_of="Q1"),
        ex("EX-CD", "Yes. We expect Care Delivery to reach breakeven on adjusted operating income in 2027."),
        op_intro("AN-2"),
        q("AN-2", "If Congress moves on PBM delinking, what happens to the economics of the pharmacy services business?",
          [("If Congress moves on PBM delinking, what happens to the economics of the pharmacy services business", "FQ-008-P1", ["FQ-008"])],
          reminders=["REM-06"]),
        ex("EX-PS", "Delinking would change how we're paid, not the value we deliver. About a quarter of our commercial clients already use a fee-based model -"),
        q("AN-2", "Sorry - and on GLP-1s, how many of your clients cover them for weight loss?",
          [("on GLP-1s, how many of your clients cover them for weight loss", "FQ-009-P1", ["FQ-009"])],
          follow_up_of="Q3", reminders=["REM-03"], markers=["crosstalk"]),
        ex("EX-PS", "That's a client decision; about half of our commercial clients cover them with utilization management."),
        op_intro("AN-5"),
        q("AN-5", "How is January tracking on utilization - anything notable in the first few weeks of the year?",
          [("How is January tracking on utilization - anything notable in the first few weeks of the year", "FQ-R05", [])],
          reminders=["REM-08"]),
        ex("EX-CFO", "We're not going to comment on quarter-to-date trends; our guidance reflects what we know today."),
        q("AN-5", "Fair enough. Any early view on fiscal 2028?",
          [("Any early view on fiscal 2028", "FQ-R02", [])], follow_up_of="Q5"),
        ex("EX-CFO", "We'll update the longer-term framework at investor day."),
        op_intro("AN-1"),
        q("AN-1", "What is your international expansion strategy in Europe?",
          [("What is your international expansion strategy in Europe", "ABSTAIN", [])]),
        ex("EX-CEO", "We're focused on our U.S. businesses; happy to follow up offline."),
        q("AN-1", "Okay. Then on the dividend - what's your target payout ratio?",
          [("on the dividend - what's your target payout ratio", "FQ-014-P1", ["FQ-014"])], follow_up_of="Q7"),
        ex("EX-CFO", "Thirty-five to forty percent of adjusted earnings."),
        op_intro("AN-3"),
        q("AN-3", "Can you confirm whether the large regional health plan client is renewing with you?",
          [("Can you confirm whether the large regional health plan client is renewing with you", "FQ-R04", [])], reminders=["REM-09"]),
        ex("EX-PS", "We don't comment on individual clients; overall retention was about ninety-eight percent."),
        ("operator", "OPERATOR", "That concludes today's call. Thank you for participating.", [], None),
    ]

    def timeline(sid, name, wps, segs):
        out, t, qn = [], 0.0, 0
        for seq, (role, spk, text, markers, expected) in enumerate(segs, 1):
            dur = round(max(1.2, len(text.split()) / wps), 2)
            start = round(t - 1.0, 2) if "crosstalk" in markers and out else round(t, 2)
            rec = {"seq": seq, "speaker_role": role, "speaker_id": spk, "t_start_s": start, "t_end_s": round(start + dur, 2),
                   "text": text, "markers": markers}
            if expected:
                expected = dict(expected)
                if expected["is_question"]:
                    qn += 1
                    expected["question_id"] = f"Q{qn}"
                rec["expected"] = expected
            out.append(rec)
            t = start + dur + (0.9 if role != "operator" else 0.6)
        return {"id": sid, "name": name, "pace_words_per_second": wps, "duration_s": round(t, 1), "segments": out}

    return {
        "_note": "Scripted, deterministic earnings-call simulation. Times are offsets in seconds from session start. Markers: 'crosstalk' "
                 "(overlaps the previous segment by 1 s), 'noise' (line noise; the transcript keeps a [line noise] tag). Only analyst "
                 "segments with expected.is_question=true are questions; executive and operator speech must never be matched as questions. "
                 "'parts' are the labelled sub-questions for multi-part segmentation; 'follow_up_of' refers to a question_id in the same "
                 "session; 'reminders' are the reminder cards expected to trigger.",
        "speakers": {"OPERATOR": "Conference operator", **{e["id"]: e["label"] for e in EXECUTIVES},
                     **{p["id"]: f"{p['name']} ({p['firm']})" for p in PERSONAS}},
        "sessions": [timeline("SIM-A", "Rehearsal A - core topics, multi-part and nested follow-ups", 2.6, sim_a),
                     timeline("SIM-B", "Rehearsal B - curveballs, redirects, interruptions and abstain", 2.8, sim_b)],
    }


# --------------------------------------------------------------------------------------
# Main build
# --------------------------------------------------------------------------------------
def build_practice(focus, rng):
    practice = []
    by_id = {f["id"]: f for f in focus}
    for fid, items in PRACTICE.items():
        fqj = by_id[fid]
        kps = fqj["key_points"]
        assert len(kps) == len(items), fid
        req_idx = [i for i, k in enumerate(kps) if k["required"]]
        fig_idx = [i for i in req_idx if kps[i]["figures"]]
        opt_idx = [i for i, k in enumerate(kps) if not k["required"]]

        def make(category, parts, verdicts, mode, note, extra=None):
            rec = {"id": f"PA-{len(practice) + 1:03d}", "focus_question_id": fid, "executive_id": fqj["executive_id"],
                   "category": category, "input_mode": mode, "answer": " ".join(p for p in parts if p),
                   "expected": [{"key_point_id": kps[i]["id"], "verdict": verdicts[i]} for i in range(len(kps))], "notes": note}
            if extra:
                rec.update(extra)
            practice.append(rec)

        # A: correct paraphrase - must never be penalised
        parts = [SPOKEN_OVERRIDE.get((fid, i), p) for i, (p, _v, _c) in enumerate(items)]
        mode = "voice" if (fid, 0) in SPOKEN_OVERRIDE or len(practice) % 8 == 0 else "text"
        if mode == "voice" and not parts[0].startswith("So"):
            parts[0] = "So, " + parts[0][0].lower() + parts[0][1:]
        make("paraphrase_correct", parts, ["covered"] * len(kps), mode,
             "Correct paraphrase of every key point; must score all covered." +
             (" Spoken-number transcript: figure check must normalise words to numbers." if (fid, 0) in SPOKEN_OVERRIDE else ""))

        # B: wrong figure
        if fig_idx:
            tgt = fig_idx[0]
            para = items[tgt][0]
            num = next((fg["number"] for fg in kps[tgt]["figures"] if fg["number"] in para), None)
            assert num, (fid, para)
            dec = len(num.split(".")[1]) if "." in num else 0
            step = rng.choice([3, 4, 6, -3]) * (10 ** -dec) if dec else rng.choice([2, 3, 5])
            wrong = f"{float(num) + step:.{dec}f}"
            parts = [p for p, _v, _c in items]
            parts[tgt] = para.replace(num, wrong, 1)
            v = ["covered"] * len(kps)
            v[tgt] = "incorrect"
            make("wrong_figure", parts, v, "text", f"States {wrong} instead of {num}; the figure check must flag it incorrect.",
                 {"wrong_figure": {"key_point_id": kps[tgt]["id"], "expected": num, "given": wrong}})

        # C: omission of a required key point
        om = req_idx[-1]
        parts = [p for i, (p, _v, _c) in enumerate(items) if i != om]
        v = ["covered"] * len(kps)
        v[om] = "missing"
        make("omission", parts, v, "voice" if len(practice) % 3 == 0 else "text", f"Omits required key point {kps[om]['id']}.")

        # D: mixed - vague (partial) + contradiction (incorrect) or optional omission
        parts = [p for p, _v, _c in items]
        v = ["covered"] * len(kps)
        vague_i = next((i for i in req_idx if items[i][1]), None)
        if vague_i is not None:
            parts[vague_i] = items[vague_i][1]
            v[vague_i] = "partial"
        contra_i = next((i for i, it in enumerate(items) if it[2] and i != vague_i), None)
        if contra_i is not None:
            parts[contra_i] = items[contra_i][2]
            v[contra_i] = "incorrect"
            note = "One key point vague (partial) and one contradicted (incorrect)."
        elif opt_idx and opt_idx[0] != vague_i:
            parts[opt_idx[0]] = None
            v[opt_idx[0]] = "missing"
            note = "One key point vague (partial); optional key point omitted (missing, not required)."
        else:
            note = "One key point vague (partial)."
        make("mixed", parts, v, "text", note)
    return practice


def main():
    rng = random.Random(SEED)
    os.makedirs(OUT, exist_ok=True)
    fq_pages, pm_pages, total_pages, layout = build_pdf(os.path.join(OUT, "focus_questions.pdf"))

    focus = []
    for f in FQ:
        kps = [{"id": f"{f['id']}-KP{i}", "text": t, "figures": figures(t),
                "required": req} for i, (t, req) in enumerate(f["kps"], 1)]
        focus.append({
            "id": f["id"], "type": "redirect" if f["section"] == "IR Redirects" else "standard",
            "topic": f["topic"], "section": f["section"], "pages": fq_pages[f["id"]],
            "executive_id": f["owner"], "speaker": EXEC[f["owner"]]["label"],
            "canonical_question": f["canonical"], "approved_answer": f["answer"], "key_points": kps,
            "if_pressed": [{"id": child_id(f["id"], i), "trigger": t, "answer": b, "pages": [fq_pages[f["id"]][-1]]}
                           for i, (t, b, _q) in enumerate(f["if_pressed"], 1)],
            "internal_notes": f["internal"], "placemat_ref": EXEC[f["owner"]]["placemat_id"],
            "disclosure_status": "approved", "version": 1, "approved_by": "EX-IR", "approved_on": APPROVED_ON,
        })
    practice = build_practice(focus, rng)
    placemats = [{"id": pm, "executive_id": o, "title": t, "page": pm_pages[pm], "key_messages": m,
                  "focus_question_ids": [f["id"] for f in FQ if f["owner"] == o]} for pm, o, t, m in PLACEMATS]

    variants, evalset = [], []

    def ev(**kw):
        evalset.append({"id": f"E-{len(evalset) + 1:03d}", **kw})

    for f in FQ:
        fid = f["id"]
        variants.append((f"{fid}-V0", fid, fid, f["canonical"], "canonical"))
        for i, v in enumerate(f["variants"], 1):
            variants.append((f"{fid}-V{i}", fid, fid, v, "variant"))
        for j, v in enumerate(f["syn"], 1):
            variants.append((f"{fid}-S{j}", fid, fid, v, "synonym"))
        for ci, (trigger, _b, qs) in enumerate(f["if_pressed"], 1):
            cid = child_id(fid, ci)
            variants.append((f"{cid}-V0", fid, cid, f"If pressed on {trigger}", "if_pressed_trigger"))
            if qs:
                variants.append((f"{cid}-V1", fid, cid, qs[0], "follow_up"))
                ev(question=qs[1], expected_id=cid, acceptable_ids=[fid], kind="follow_up", context_id=fid)
        kind = "redirect" if f["section"] == "IR Redirects" else "paraphrase"
        for h in f["heldout"]:
            ev(question=h, expected_id=fid, acceptable_ids=[], kind=kind)
    for qtext, exp, syn in SYNONYM_EVAL:
        parent = exp.split("-P")[0]
        ev(question=qtext, expected_id=exp, acceptable_ids=[parent] if parent != exp else [], kind="synonym", synonym=syn)
    for qtext in ABSTAIN:
        ev(question=qtext, expected_id="ABSTAIN", acceptable_ids=[], kind="out_of_scope")
    for i, parts in enumerate(MULTI_PART):
        body = ", and ".join(p[0] for p in parts)
        wrapper = MULTI_PART_WRAPPERS[i % len(MULTI_PART_WRAPPERS)]
        if wrapper.split("{}")[0].rstrip().endswith("."):
            body = body[0].upper() + body[1:]
        ev(question=wrapper.format(body), expected_id=parts[0][1], acceptable_ids=[],
           kind="multi_part", expected_ids=[p[1] for p in parts],
           parts=[{"text": p[0], "expected_id": p[1], "acceptable_ids": p[2]} for p in parts])

    live = build_live_script()

    # ---- sanity checks: ids exist; IR rules fire exactly where expected
    ids = {f["id"] for f in FQ} | {child_id(f["id"], i) for f in FQ for i in range(1, len(f["if_pressed"]) + 1)} | {"ABSTAIN"}
    problems = []

    def check(tag, ref, text, exp):
        h = rule_hit(text)
        if exp.startswith("FQ-R") and h != exp:
            problems.append((tag + "-MISS", ref, text, h))
        if not exp.startswith("FQ-R") and h:
            problems.append((tag + "-FALSE", ref, text, h))

    for e in evalset:
        for x in [e["expected_id"], *e.get("expected_ids", []), *e["acceptable_ids"]]:
            assert x in ids, (e["id"], x)
        for p in e.get("parts") or [{"text": e["question"], "expected_id": e["expected_id"]}]:
            check("EVAL", e["id"], p["text"], p["expected_id"])
    for _vid, _fid, bid, text, src in variants:
        if not bid.startswith("FQ-R"):
            check("VARIANT", bid, text, bid)
    for s in live["sessions"]:
        for seg in s["segments"]:
            for p in (seg.get("expected") or {}).get("parts", []):
                assert p["expected_id"] in ids, p
                check("LIVE", f"{s['id']}#{seg['seq']}", p["text"], p["expected_id"])
    for p in practice:
        assert p["focus_question_id"] in ids
    for p in problems:
        print("RULE CHECK:", p)
    assert not problems, "IR rule checks failed"

    # ---- write
    def dump(name, obj):
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as fh:
            json.dump(obj, fh, indent=2, ensure_ascii=False)
            fh.write("\n")

    dump("company_facts.json", COMPANY)
    dump("executives.json", EXECUTIVES)
    dump("analyst_personas.json", PERSONAS)
    dump("focus_questions.json", {"document": "focus_questions.pdf", "title": "Contoso Health 4Q FY2026 Earnings Call Focus Questions",
                                  "page_count": total_pages, "placemats": placemats, "focus_questions": focus})
    dump("collateral_layout.json", layout)
    dump("ir_rules.json", IR_RULES)
    dump("synonyms.json", {
        "_note": "Send 'name', 'format' and 'synonyms' as the Azure AI Search synonym map body. 'groups' is the readable form, "
                 "also used for query expansion by the pgvector retriever and the offline mock search.",
        "name": "podium-synonyms", "format": "solr",
        "synonyms": "\n".join(", ".join(g) for g, _n in SYNONYM_GROUPS),
        "groups": [{"terms": g, "type": "equivalent", "note": n} for g, n in SYNONYM_GROUPS],
    })
    dump("reminders.json", [{"id": i, "title": t, "keywords": k, "severity": s, "approved_text": txt, "related_ids": r,
                             "cooldown_seconds": 120, "approved_by": "EX-IR", "approved_on": APPROVED_ON}
                            for i, t, k, s, txt, r in REMINDERS])
    dump("live_simulation_script.json", live)
    with open(os.path.join(OUT, "question_variants.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["variant_id", "focus_question_id", "block_id", "text", "source"])
        w.writerows(variants)
    with open(os.path.join(OUT, "eval_set.jsonl"), "w", encoding="utf-8") as fh:
        for e in evalset:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")
    with open(os.path.join(OUT, "practice_answers.jsonl"), "w", encoding="utf-8") as fh:
        for p in practice:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")

    count = lambda xs, k: {v: sum(1 for x in xs if x[k] == v) for v in dict.fromkeys(x[k] for x in xs)}  # noqa: E731
    print(f"focus_questions={len(focus)} {count(focus, 'type')} if_pressed={sum(len(f['if_pressed']) for f in focus)} "
          f"key_points={sum(len(f['key_points']) for f in focus)} internal_notes={sum(len(f['internal_notes']) for f in focus)} placemats={len(placemats)}")
    print(f"pdf_pages={total_pages} layout_paragraphs={len(layout['paragraphs'])} grey_spans={len(layout['styles'])}")
    print(f"variants={len(variants)} eval={len(evalset)} {count(evalset, 'kind')}")
    print(f"practice_answers={len(practice)} {count(practice, 'category')}")
    print(f"personas={len(PERSONAS)} reminders={len(REMINDERS)} rules={len(IR_RULES)} synonym_groups={len(SYNONYM_GROUPS)}")
    segs = [g for s in live["sessions"] for g in s["segments"]]
    print(f"live sessions={len(live['sessions'])} segments={len(segs)} "
          f"questions={sum(1 for g in segs if g.get('expected', {}).get('is_question'))} "
          f"sub_questions={sum(len(g.get('expected', {}).get('parts', [])) for g in segs)}")


if __name__ == "__main__":
    main()
