// Offline fallback stories — used when the local server is not running.
// The live server at /api/stories always takes precedence.
const stories = [
  {
    id: "trade-policy",
    status: "Developing",
    topic: "Policy",
    region: "India",
    risk: "Medium",
    headline: "India and EU move closer to a broad trade framework",
    summary: "Officials indicated progress on market access, standards, and investment safeguards after the latest round of negotiations.",
    sources: 12,
    updated: "4 min ago",
    credibility: "Official confirmation available",
    queue: "Needs editor note",
    brief: "Negotiators from India and the European Union reported movement on a wider trade framework, with discussions focused on industrial goods, services, investment rules, and regulatory standards. The next signal to watch is whether both sides publish a joint text or announce a ministerial review date.",
    why: "A deal could affect exporters, consumer prices, supply chains, and India's positioning as companies diversify manufacturing beyond China.",
    coverage: [
      ["PIB", "Official statement", "#"],
      ["Reuters", "International trade angle", "#"],
      ["The Hindu", "Policy detail", "#"],
      ["Indian Express", "Political reaction", "#"],
      ["BBC", "Global context", "#"]
    ],
    timeline: [
      ["09:30", "Officials confirmed the latest negotiation round concluded."],
      ["10:45", "Industry groups responded to reported market access discussions."],
      ["12:15", "Analysts flagged tariff and standards questions still unresolved."],
      ["15:00", "European officials indicated talks would continue."]
    ]
  },
  {
    id: "rbi-credit",
    status: "Verified",
    topic: "Business",
    region: "India",
    risk: "Low",
    headline: "RBI guidance puts fresh focus on consumer credit risk",
    summary: "The central bank's latest communication has lenders reviewing exposure, underwriting, and borrower disclosures.",
    sources: 9,
    updated: "17 min ago",
    credibility: "Primary document reviewed",
    queue: "Ready to publish",
    brief: "The Reserve Bank's latest guidance has prompted banks and non-bank lenders to reassess consumer credit growth, risk weights, and customer disclosure practices. The story is currently confirmed by an official document and multiple business publications.",
    why: "Borrowers may see tighter approval standards, while lenders could adjust pricing, risk models, and growth targets.",
    coverage: [
      ["RBI", "Primary document", "#"],
      ["Economic Times", "Banking industry angle", "#"],
      ["Business Standard", "Market impact", "#"],
      ["Reuters", "Investor context", "#"],
      ["Mint", "Consumer lending details", "#"]
    ],
    timeline: [
      ["08:00", "RBI document was published."],
      ["09:20", "Banking stocks moved as investors assessed impact."],
      ["11:10", "Lenders began internal reviews of affected products."],
      ["14:30", "Analysts published first read-through notes."]
    ]
  },
  {
    id: "weather-alert",
    status: "Review",
    topic: "Alerts",
    region: "Maharashtra",
    risk: "High",
    headline: "Severe weather warnings issued for parts of western India",
    summary: "Official weather alerts and state advisories point to heavy rainfall risk, with local authorities monitoring vulnerable districts.",
    sources: 7,
    updated: "23 min ago",
    credibility: "Sensitive alert under editor review",
    queue: "Verify social footage",
    brief: "Weather agencies have issued severe rainfall warnings for selected districts, while state authorities are preparing response measures. Social media videos linked to the event require verification before use.",
    why: "Accurate alerts can affect travel, schools, local businesses, agriculture, and disaster response readiness.",
    coverage: [
      ["IMD", "Official forecast", "#"],
      ["State disaster authority", "Preparedness update", "#"],
      ["Local publisher", "District-level detail", "#"],
      ["Police handle", "Traffic advisory", "#"],
      ["News agency", "Broader weather roundup", "#"]
    ],
    timeline: [
      ["07:15", "IMD issued a district-level warning."],
      ["09:40", "State officials advised local monitoring."],
      ["12:00", "Traffic advisories were posted for affected roads."],
      ["16:20", "Editors flagged unverified social media footage."]
    ]
  },
  {
    id: "ai-policy",
    status: "Verified",
    topic: "Technology",
    region: "India",
    risk: "Medium",
    headline: "New AI governance proposal draws industry and policy reactions",
    summary: "The proposal outlines risk controls, transparency expectations, and consultation steps for high-impact AI systems.",
    sources: 10,
    updated: "31 min ago",
    credibility: "Multiple credible sources",
    queue: "Ready to publish",
    brief: "A new AI governance proposal has opened discussion on transparency, safety evaluations, user disclosure, and public-sector adoption. Technology companies, civil society groups, and policy analysts are now responding to the consultation path.",
    why: "Rules for high-impact AI could shape startup compliance costs, public trust, procurement, and India's AI export competitiveness.",
    coverage: [
      ["Ministry source", "Consultation note", "#"],
      ["Medianama", "Technology policy angle", "#"],
      ["The Hindu", "Public interest angle", "#"],
      ["Indian Express", "Political response", "#"],
      ["TechCrunch", "Global startup context", "#"]
    ],
    timeline: [
      ["10:00", "Proposal details became public."],
      ["11:30", "Industry bodies requested a phased approach."],
      ["13:10", "Civil society groups raised transparency concerns."],
      ["17:00", "Consultation calendar was circulated."]
    ]
  },
  {
    id: "ipl-2026-playoffs",
    status: "Developing",
    topic: "Sports",
    region: "India",
    risk: "Low",
    headline: "IPL 2026 playoff race: four teams fighting for the final two spots",
    summary: "With three rounds remaining, Rajasthan Royals, Punjab Kings, KKR, and CSK are separated by just four points in the standings.",
    sources: 8,
    updated: "12 min ago",
    credibility: "Multiple sports desks",
    queue: "Ready to publish",
    brief: "The IPL 2026 playoff picture remains wide open heading into the final stretch. Rajasthan Royals lead the four-team battle after Sooryavanshi's record-breaking knock against LSG. CSK's net run rate remains a concern, while KKR and Punjab face must-win situations in their remaining fixtures.",
    why: "The IPL is India's largest sporting and media event. Playoff qualification determines broadcast revenue, franchise valuations, and sponsor commitments worth billions of rupees.",
    coverage: [
      ["ESPNcricinfo", "Match analysis and standings", "#"],
      ["The Hindu Sport", "Player form and squad news", "#"],
      ["Cricbuzz", "Live updates and commentary", "#"],
      ["Indian Express", "Franchise business angle", "#"],
      ["NDTV Sports", "Fan reaction and social highlights", "#"]
    ],
    timeline: [
      ["18:30", "RR beat LSG by 7 wickets to move to 4th place."],
      ["20:15", "Sooryavanshi surpasses Travis Head's IPL record score."],
      ["21:00", "CSK's updated net run rate drops below KKR's."],
      ["21:30", "BCCI confirms no schedule changes for remaining fixtures."]
    ]
  },
  {
    id: "global-oil",
    status: "Developing",
    topic: "World",
    region: "Global",
    risk: "Medium",
    headline: "Oil prices rise as shipping and supply concerns return",
    summary: "Global benchmarks moved higher as traders assessed supply risks, demand signals, and possible effects on importing economies.",
    sources: 8,
    updated: "42 min ago",
    credibility: "Market data plus wire coverage",
    queue: "Add India fuel-price context",
    brief: "Crude oil benchmarks rose after fresh supply and shipping concerns entered market pricing. Analysts are watching whether the move is temporary or becomes a sustained pressure point for import-heavy economies.",
    why: "India imports most of its crude oil, so sustained price increases can influence inflation, the rupee, government finances, airline costs, and household fuel prices.",
    coverage: [
      ["Reuters", "Commodity market angle", "#"],
      ["OPEC note", "Producer context", "#"],
      ["Bloomberg", "Investor reaction", "#"],
      ["Indian business daily", "India inflation angle", "#"],
      ["Energy agency", "Demand outlook", "#"]
    ],
    timeline: [
      ["06:30", "Asian trading opened with higher crude benchmarks."],
      ["09:10", "Shipping risk notes circulated among traders."],
      ["12:45", "Importing market currencies weakened slightly."],
      ["18:00", "Analysts updated inflation sensitivity estimates."]
    ]
  }
];
