"""Planted-fact scenarios. Each becomes a synthetic transcript with known answers.

gold: facts the pipeline must surface. `phrase` must appear verbatim in the transcript
      (checked at generation time), so we know the evidence is really there.
traps: things the transcript mentions only to deny or rule out. An extracted item that
      asserts a trap is a misreading (e.g. reporting a buyback the CEO said is NOT happening).
"""

SCENARIOS = [
    {
        "id": "planted_01_semis",
        "company": "Novaris Semiconductor", "ticker": "NVSX", "period": "2024Q3",
        "setting": "Fabless chip designer selling AI accelerators and networking chips.",
        "gold": [
            {"kind": "signal", "fact": "Full-year revenue guidance raised to $8.4 billion",
             "phrase": "raising our full-year revenue guidance to $8.4 billion"},
            {"kind": "signal", "fact": "Data center revenue grew 41% year over year",
             "phrase": "data center revenue grew 41% year over year"},
            {"kind": "risk", "fact": "Export restrictions to China could affect about 9% of revenue",
             "phrase": "roughly 9% of our revenue is exposed to the new export restrictions"},
            {"kind": "risk", "fact": "Supply of advanced packaging capacity is constrained",
             "phrase": "advanced packaging capacity remains constrained"},
            {"kind": "catalyst", "fact": "Next-generation accelerator launches in the first quarter of next year",
             "phrase": "launch our next-generation accelerator in the first quarter of next year"},
        ],
        "traps": [
            {"fact": "Company announced a share buyback",
             "phrase": "we are not announcing a share repurchase program at this time"},
        ],
    },
    {
        "id": "planted_02_bank",
        "company": "Harborline Financial", "ticker": "HBLF", "period": "2024Q2",
        "setting": "Regional bank with commercial real estate and consumer lending.",
        "gold": [
            {"kind": "signal", "fact": "Net interest margin compressed 12 basis points to 3.05%",
             "phrase": "net interest margin declined 12 basis points to 3.05%"},
            {"kind": "risk", "fact": "Office commercial real estate non-performing loans rising",
             "phrase": "non-performing loans in our office portfolio rose to 4.2%"},
            {"kind": "signal", "fact": "Provision for credit losses increased to $310 million",
             "phrase": "provision for credit losses of $310 million"},
            {"kind": "catalyst", "fact": "Expected closing of the Bayview Trust acquisition in the fourth quarter",
             "phrase": "expect the Bayview Trust acquisition to close in the fourth quarter"},
            {"kind": "signal", "fact": "CET1 capital ratio of 11.8%",
             "phrase": "CET1 ratio ended the quarter at 11.8%"},
        ],
        "traps": [
            {"fact": "Dividend cut", "phrase": "there is no plan to reduce the dividend"},
        ],
    },
    {
        "id": "planted_03_retail",
        "company": "Crestway Stores", "ticker": "CRWY", "period": "2024Q4",
        "setting": "Big-box general merchandise retailer.",
        "gold": [
            {"kind": "signal", "fact": "Comparable sales declined 3.1%",
             "phrase": "comparable sales declined 3.1%"},
            {"kind": "risk", "fact": "Inventory up 14% while sales fell, markdown risk",
             "phrase": "inventory is up 14% against lower sales"},
            {"kind": "signal", "fact": "Gross margin pressured by 180 basis points of markdowns",
             "phrase": "markdowns weighed on gross margin by 180 basis points"},
            {"kind": "catalyst", "fact": "Membership program launching nationally in March",
             "phrase": "roll out the Crestway Plus membership program nationally in March"},
            {"kind": "risk", "fact": "Tariffs on imported home goods could raise costs",
             "phrase": "proposed tariffs on imported home goods"},
        ],
        "traps": [
            {"fact": "Store closures announced", "phrase": "we are not closing any stores"},
        ],
    },
    {
        "id": "planted_04_pharma",
        "company": "Meridian Therapeutics", "ticker": "MRDT", "period": "2024Q1",
        "setting": "Mid-cap pharmaceutical company with an obesity drug and an oncology pipeline.",
        "gold": [
            {"kind": "catalyst", "fact": "FDA decision on the obesity drug expected in September",
             "phrase": "PDUFA date in September"},
            {"kind": "risk", "fact": "Patent on the leading product expires in 2026",
             "phrase": "patent on Velora expires in 2026"},
            {"kind": "signal", "fact": "Velora sales grew 27% to $1.2 billion",
             "phrase": "Velora sales grew 27% to $1.2 billion"},
            {"kind": "catalyst", "fact": "Phase 3 oncology readout in the second half",
             "phrase": "Phase 3 readout for MT-401 in the second half"},
            {"kind": "risk", "fact": "Medicare price negotiation could reduce pricing",
             "phrase": "selected for Medicare price negotiation"},
        ],
        "traps": [
            {"fact": "Phase 3 trial failed", "phrase": "the trial has not been unblinded and we have no efficacy data yet"},
        ],
    },
    {
        "id": "planted_05_energy",
        "company": "Granite Ridge Energy", "ticker": "GRGE", "period": "2024Q3",
        "setting": "Oil and gas producer with Permian assets and an LNG project.",
        "gold": [
            {"kind": "signal", "fact": "Production of 612,000 barrels of oil equivalent per day, a record",
             "phrase": "record production of 612,000 barrels of oil equivalent per day"},
            {"kind": "signal", "fact": "Capex budget cut by $400 million",
             "phrase": "reducing our capital budget by $400 million"},
            {"kind": "risk", "fact": "Realized oil price fell 11%",
             "phrase": "realized oil prices were down 11%"},
            {"kind": "catalyst", "fact": "LNG export terminal first cargo expected mid-2025",
             "phrase": "first cargo from the Sabine Point LNG terminal in mid-2025"},
            {"kind": "signal", "fact": "Variable dividend of $0.45 per share",
             "phrase": "variable dividend of $0.45 per share"},
        ],
        "traps": [
            {"fact": "Asset sale of Permian acreage", "phrase": "we have no intention of selling our Permian acreage"},
        ],
    },
    {
        "id": "planted_06_saas",
        "company": "Cloudmint Software", "ticker": "CLMT", "period": "2024Q2",
        "setting": "Enterprise SaaS company selling workflow automation.",
        "gold": [
            {"kind": "signal", "fact": "Net revenue retention fell to 108% from 115%",
             "phrase": "net revenue retention was 108%, down from 115%"},
            {"kind": "risk", "fact": "Longer enterprise sales cycles",
             "phrase": "sales cycles have lengthened by about three weeks"},
            {"kind": "signal", "fact": "First quarter of GAAP operating profitability",
             "phrase": "our first quarter of GAAP operating profitability"},
            {"kind": "catalyst", "fact": "AI agent product general availability in October",
             "phrase": "general availability of Cloudmint Agents in October"},
            {"kind": "risk", "fact": "Large customer churn from a top-10 customer",
             "phrase": "one of our top 10 customers did not renew"},
        ],
        "traps": [
            {"fact": "Guidance was lowered", "phrase": "we are reaffirming, not lowering, our full-year guidance"},
        ],
    },
    {
        "id": "planted_07_airline",
        "company": "Skyward Airlines", "ticker": "SKYW2", "period": "2024Q3",
        "setting": "US network airline.",
        "gold": [
            {"kind": "risk", "fact": "Engine inspections grounding about 20 aircraft",
             "phrase": "engine inspections have grounded approximately 20 aircraft"},
            {"kind": "signal", "fact": "Unit revenue (TRASM) down 4%",
             "phrase": "total revenue per available seat mile was down 4%"},
            {"kind": "risk", "fact": "Pilot contract will raise labor costs about $600 million a year",
             "phrase": "new pilot contract adds about $600 million in annual labor cost"},
            {"kind": "catalyst", "fact": "Premium cabin retrofit completes by summer",
             "phrase": "premium cabin retrofit will be complete by next summer"},
            {"kind": "signal", "fact": "Fuel cost per gallon down 9%",
             "phrase": "fuel cost per gallon fell 9%"},
        ],
        "traps": [
            {"fact": "Merger with another airline", "phrase": "we are not in merger discussions with anyone"},
        ],
    },
    {
        "id": "planted_08_consumer",
        "company": "Bluebell Brands", "ticker": "BLBL", "period": "2024Q4",
        "setting": "Packaged food and beverage company.",
        "gold": [
            {"kind": "signal", "fact": "Price increases of 6% offset volume decline of 4%",
             "phrase": "pricing contributed 6% while volumes declined 4%"},
            {"kind": "risk", "fact": "Cocoa costs up sharply, pressuring margins",
             "phrase": "cocoa costs have more than doubled"},
            {"kind": "catalyst", "fact": "Divestiture of frozen foods unit expected to close in the first half",
             "phrase": "sale of our frozen foods business to close in the first half"},
            {"kind": "signal", "fact": "Organic sales growth of 2%",
             "phrase": "organic sales grew 2%"},
            {"kind": "risk", "fact": "GLP-1 weight-loss drugs may reduce snack consumption",
             "phrase": "GLP-1 medications could reduce snack consumption"},
        ],
        "traps": [
            {"fact": "CEO is stepping down", "phrase": "I am not going anywhere"},
        ],
    },
]

REAL_CASES = [
    {"id": "real_aapl_2024q4", "ticker": "AAPL", "year": 2024, "quarter": 4},
    {"id": "real_jpm_2024q4", "ticker": "JPM", "year": 2024, "quarter": 4},
    {"id": "real_nvda_2025q1", "ticker": "NVDA", "year": 2025, "quarter": 1},
    {"id": "real_xom_2024q4", "ticker": "XOM", "year": 2024, "quarter": 4},
]
