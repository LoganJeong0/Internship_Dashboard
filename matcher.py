"""Reads skills out of text and scores internships against a resume. Runs fully offline."""
import re
from functools import lru_cache

# skill: (role families, aliases). Aliases ignore case, except those starting with "=",
# which are ordinary English words too ("react", "excel") and must be capitalised in job ads.
_S = {
    "Python": ("software data quant", "python"),
    "Java": ("software", "java"),
    "JavaScript": ("software", "javascript|=JS"),
    "TypeScript": ("software", "typescript"),
    "C++": ("software hardware quant", "c++|cpp"),
    "C#": ("software", "c#"),
    "Rust": ("software", "=Rust"),
    "Kotlin": ("software", "kotlin"),
    "Swift": ("software", "=Swift|swiftui"),
    "Ruby": ("software", "=Ruby|ruby on rails"),
    "PHP": ("software", "php"),
    "Scala": ("software data", "=Scala"),
    "HTML/CSS": ("software design", "html|css|html5|css3"),
    "React": ("software", "=React|react.js|reactjs|react native|next.js|nextjs"),
    "Angular": ("software", "=Angular|angularjs"),
    "Vue": ("software", "vue|vue.js"),
    "Node.js": ("software", "node.js|nodejs|express.js"),
    "Django": ("software", "django"),
    "Flask": ("software", "=Flask|fastapi"),
    "Spring Boot": ("software", "spring boot|spring framework"),
    ".NET": ("software", ".net|asp.net"),
    "REST APIs": ("software", "rest api|rest apis|restful|graphql"),
    "SQL": ("software data", "sql|mysql|postgresql|postgres|sqlite|sql server"),
    "NoSQL": ("software data", "nosql|mongodb|redis|dynamodb|cassandra|firebase"),
    "Git": ("software", "=Git|github|gitlab"),
    "Linux": ("software security", "linux|unix"),
    "Bash": ("software", "=Bash|shell scripting"),
    "Docker": ("software", "docker|containerization"),
    "Kubernetes": ("software", "kubernetes|k8s"),
    "AWS": ("software", "aws|amazon web services"),
    "Azure": ("software", "azure"),
    "Google Cloud": ("software", "gcp|google cloud"),
    "CI/CD": ("software", "ci/cd|jenkins|github actions|continuous integration"),
    "Terraform": ("software", "terraform"),
    "Distributed systems": ("software", "distributed systems|microservices"),
    "Data structures & algorithms": ("software", "data structures|algorithms"),
    "Object-oriented programming": ("software", "object-oriented|object oriented|oop"),
    "Android": ("software", "android"),
    "iOS": ("software", "ios"),
    "Unity": ("software", "=Unity|unreal engine"),
    "Machine learning": ("data", "machine learning|scikit-learn|sklearn|xgboost"),
    "Deep learning": ("data", "deep learning|neural networks|neural network|keras"),
    "PyTorch": ("data", "pytorch"),
    "TensorFlow": ("data", "tensorflow"),
    "NLP": ("data", "nlp|natural language processing"),
    "LLMs": ("data", "llm|llms|large language models|generative ai|langchain"),
    "Computer vision": ("data", "computer vision|opencv"),
    "Reinforcement learning": ("data", "reinforcement learning"),
    "Pandas/NumPy": ("data quant", "pandas|numpy"),
    "Spark": ("data", "=Spark|pyspark|apache spark|databricks"),
    "Hadoop": ("data", "hadoop"),
    "Kafka": ("software data", "kafka"),
    "Airflow": ("data", "airflow"),
    "ETL": ("data", "etl|data pipelines|data pipeline|data engineering"),
    "Snowflake": ("data", "=Snowflake|bigquery|redshift"),
    "Tableau": ("data business", "tableau"),
    "Power BI": ("data business", "power bi|powerbi"),
    "Data analysis": ("data business", "data analysis|data analytics"),
    "Data visualization": ("data", "data visualization|matplotlib|d3.js"),
    "Statistics": ("data quant", "statistics|statistical analysis|statistical modeling|regression"),
    "A/B testing": ("data product", "a/b testing|experimentation"),
    "SAS/SPSS/Stata": ("data", "=SAS|spss|stata"),
    "MATLAB": ("hardware mechanical quant", "matlab|simulink"),
    "Stochastic calculus": ("quant", "stochastic calculus|stochastic processes|time series"),
    "Derivatives": ("quant finance", "options pricing|derivatives|algorithmic trading"),
    "Verilog/VHDL": ("hardware", "verilog|systemverilog|vhdl|rtl"),
    "FPGA": ("hardware", "fpga|fpgas"),
    "ASIC/VLSI": ("hardware", "asic|vlsi|cadence virtuoso|synopsys"),
    "PCB design": ("hardware", "pcb|altium|kicad|eagle cad"),
    "Embedded systems": ("hardware", "embedded systems|embedded software|firmware|microcontroller|microcontrollers|rtos"),
    "Arduino/Raspberry Pi": ("hardware", "arduino|raspberry pi|stm32|esp32"),
    "Circuit design": ("hardware", "circuit design|analog design|spice|ltspice|circuits"),
    "Lab instruments": ("hardware", "oscilloscope|oscilloscopes|soldering"),
    "Signal processing": ("hardware", "signal processing|dsp"),
    "ROS": ("hardware mechanical", "=ROS|ros2|robotics"),
    "Computer architecture": ("hardware", "computer architecture"),
    "Control systems": ("hardware mechanical", "control systems|control theory|plc"),
    "SolidWorks": ("mechanical", "solidworks|creo|catia|fusion 360|autodesk inventor|siemens nx"),
    "AutoCAD": ("mechanical civil", "autocad"),
    "CAD": ("mechanical", "=CAD|computer-aided design"),
    "FEA/CFD": ("mechanical", "fea|cfd|ansys|finite element|abaqus"),
    "GD&T": ("mechanical", "gd&t"),
    "CNC/Machining": ("mechanical", "cnc|machining|3d printing|additive manufacturing"),
    "Thermodynamics": ("mechanical", "thermodynamics|heat transfer|fluid mechanics"),
    "Lean/Six Sigma": ("mechanical operations", "six sigma|lean manufacturing"),
    "Revit": ("civil", "revit|civil 3d|=BIM"),
    "GIS": ("civil data", "gis|arcgis|qgis"),
    "Network security": ("security", "network security|wireshark|firewalls|cybersecurity"),
    "Penetration testing": ("security", "penetration testing|burp suite|metasploit|kali linux|nmap"),
    "SIEM": ("security", "siem|splunk|incident response|threat detection"),
    "Cryptography": ("security", "cryptography"),
    "Networking": ("security software", "tcp/ip|computer networks|ccna|dns"),
    "Product management": ("product", "product management|product roadmap|roadmapping|product strategy"),
    "User research": ("product design", "user research|usability testing|user interviews"),
    "Agile/Scrum": ("product software", "agile|scrum|jira"),
    "Market research": ("product marketing business", "market research|competitive analysis"),
    "Figma": ("design", "figma"),
    "UI/UX design": ("design", "ui/ux|ux design|ui design|wireframing|prototyping|user experience"),
    "Adobe Creative Suite": ("design marketing", "photoshop|illustrator|indesign|adobe creative suite|adobe creative cloud|after effects|premiere pro"),
    "Canva": ("design marketing", "canva"),
    "Excel": ("finance business", "=Excel|microsoft excel|ms excel|pivot tables|vlookup"),
    "Financial modeling": ("finance", "financial modeling|financial modelling|dcf|lbo|valuation"),
    "Accounting": ("finance", "accounting|gaap|quickbooks|bookkeeping|financial statements"),
    "Financial analysis": ("finance", "financial analysis|fp&a|forecasting|budgeting"),
    "Bloomberg": ("finance quant", "bloomberg terminal|capital iq|factset"),
    "Investment research": ("finance", "equity research|portfolio management|investment banking|private equity"),
    "Auditing": ("finance", "auditing|internal audit|tax preparation"),
    "SAP/ERP": ("operations business", "=SAP|erp|netsuite"),
    "Supply chain": ("operations", "supply chain|logistics|procurement|inventory management"),
    "Project management": ("operations business", "project management|asana|ms project"),
    "Salesforce/CRM": ("marketing business", "salesforce|crm|hubspot"),
    "PowerPoint": ("business", "powerpoint|google slides"),
    "Consulting": ("business", "consulting|case competition|stakeholder management"),
    "SEO/SEM": ("marketing", "seo|sem|google ads|google adwords"),
    "Social media": ("marketing", "social media"),
    "Content writing": ("marketing", "copywriting|content creation|content marketing|blogging"),
    "Google Analytics": ("marketing data", "google analytics"),
    "Email marketing": ("marketing", "email marketing|mailchimp|marketing campaigns"),
    "Public relations": ("marketing", "public relations|press releases|journalism"),
    "Video editing": ("marketing design", "video editing|final cut pro"),
    "Recruiting": ("people", "talent acquisition|hris|=Recruiting coordination"),
    "Wet lab": ("science", "pcr|cell culture|western blot|elisa|gel electrophoresis|pipetting|wet lab"),
    "Molecular biology": ("science", "molecular biology|crispr|genomics|microbiology"),
    "Bioinformatics": ("science data", "bioinformatics|computational biology"),
    "Chemistry techniques": ("science", "hplc|mass spectrometry|chromatography|spectroscopy|organic chemistry"),
    "Clinical research": ("science", "clinical research|clinical trials|=GCP compliance|irb"),
    "Legal research": ("legal", "legal research|westlaw|lexisnexis|contract review"),
}
FAMILIES = {
    "software": "Software", "data": "Data / AI / ML", "hardware": "Hardware / Electrical",
    "mechanical": "Mechanical / Manufacturing", "civil": "Civil / Construction",
    "security": "Security", "quant": "Quant", "product": "Product", "design": "Design",
    "finance": "Finance / Accounting", "business": "Business / Consulting",
    "operations": "Operations / Supply chain", "marketing": "Marketing / Communications",
    "people": "HR / Recruiting", "science": "Science / Healthcare", "legal": "Legal / Policy",
}
SKILLS = {name: fams.split() for name, (fams, _) in _S.items()}

_alias, _cased = {}, set()
for _name, (_, _al) in _S.items():
    for a in _al.split("|"):
        if a.startswith("="):
            a = a[1:]
            _cased.add(a.lower())
        _alias[a.lower()] = (_name, a)
_words = "|".join(re.escape(a) for a in sorted(_alias, key=len, reverse=True))
_SKILL_RE = re.compile(rf"(?<![\w.])(?:{_words})(?![\w+#])", re.I)
_LISTY = r"(?=\s*(?:[,/;)|•·]|$|\s(?:programming|language|and|or)\b))"
_LETTER_RE = {  # one-letter and very common words: only when they appear in a list
    "C": re.compile(r"(?<![\w&.'’+-])C" + _LISTY, re.M),
    "R": re.compile(r"(?<![\w&.'’+-])R" + _LISTY + r"|\bRStudio\b|\btidyverse\b|\bggplot2?\b", re.M),
    "Go": re.compile(r"\b[Gg]olang\b|(?<=[,/;(|] )Go(?=\s*[,/;)|]|\s*$)|(?<=[,/(])Go(?=[,/;)])", re.M),
}
SKILLS.update({"C": ["software", "hardware"], "R": ["data"], "Go": ["software"]})


def extract_skills(text, is_resume=False):
    found = set()
    for m in _SKILL_RE.finditer(text):
        word = m.group(0)
        name, canonical = _alias[word.lower()]
        if word.lower() in _cased and not is_resume and word != canonical:
            continue
        if word == "Excel" and not is_resume and re.match(r"\s+(in|at|as)\b", text[m.end():m.end() + 5]):
            continue
        found.add(name)
    found.update(n for n, rx in _LETTER_RE.items() if rx.search(text))
    return found


_TITLE_RE = {k: re.compile(rf"\b(?:{v})", re.I) for k, v in {
    "software": r"software|swe\b|sde\b|full.?stack|front.?end|back.?end|web dev|developer|mobile|ios\b|android|devops|cloud|platform eng|programmer|site reliability|sre\b|infrastructure eng|computer science|information technology|it\b|qa\b|application",
    "data": r"data|machine learning|ml\b|ai\b|ai/ml|artificial intelligence|deep learning|nlp|computer vision|analytics|research scien|applied scien|llm|business intelligence",
    "hardware": r"hardware|electrical|electronic|embedded|firmware|fpga|asic|silicon|vlsi|rtl|analog|circuit|pcb|rf\b|signal|semiconductor|robotic|physical design|design verification|computer engineer|avionics|controls?\b|power systems|photonic",
    "mechanical": r"mechanical|manufactur|aerospace|industrial eng|structur|propulsion|thermal|materials|automotive|process eng|quality eng|mechatronic",
    "civil": r"civil|construction|architectur(?:e|al) (?:intern|design)|surveying|transportation eng|geotech|environmental eng|water resources",
    "security": r"(?:cyber|information |network |product |application )?.?security|cyber|penetration|threat",
    "quant": r"quant|trading|trader|algorithmic",
    "product": r"product (?:manage|market|own|strateg|intern|analyst)|apm\b|program manage|tpm\b|technical program",
    "design": r"design(?:er)?\b(?! (?:verification|engineer))|ux\b|ui\b|graphic|creative|user experience",
    "finance": r"financ|account(?:ing|ant)|audit|tax\b|investment|banking|treasury|equity|wealth|actuar|underwrit|credit|fp&a|private equity|risk",
    "business": r"business|consult|strategy|corporate dev|sales|account (?:exec|manage)|customer success|partnership|management intern",
    "operations": r"operations|supply chain|logistic|procurement|sourcing|project manage|warehouse|buyer",
    "marketing": r"market(?:ing)?\b|communicat|social media|content|public relations|brand|advertis|journalis|editorial|media\b|growth",
    "people": r"human resources|hr\b|people|recruit|talent|learning (?:and|&) dev",
    "science": r"biolog|chemi|clinical|bioinformat|biotech|laborator|lab\b|pharma|medical|health|genom|neurosci|research (?:intern|assistant)|biomedical|nurs",
    "legal": r"legal|law\b|policy|compliance|regulatory|paralegal|government affairs",
}.items()}
_CATEGORY = {"Software": "software", "Software Engineering": "software", "AI/ML/Data": "data",
             "Data Science, AI & Machine Learning": "data", "Hardware": "hardware",
             "Hardware Engineering": "hardware", "Product": "product",
             "Product Management": "product", "Quant": "quant", "Quantitative Finance": "quant",
             "Software Engineer": "software", "Data Analysis": "data", "Business Analyst": "business", "Consultant": "business",
             "Marketing": "marketing", "Account": "finance", "Legal": "legal", "HR": "people", "Design": "design"}
# Majors say more about the target field than any single tool does.
_MAJORS = {
    r"computer science|software engineering|informatics|information technology": {"software": 6, "data": 3, "security": 1},
    r"data science|artificial intelligence major|b\.?s\.? in statistics": {"data": 6, "software": 2},
    r"electrical (?:and|&) computer engineering|electrical engineering|computer engineering": {"hardware": 6, "software": 2},
    r"mechanical engineering|aerospace engineering|mechatronics|industrial engineering|materials science": {"mechanical": 7, "hardware": 1},
    r"civil engineering|environmental engineering|construction management": {"civil": 7},
    r"cyber ?security|information assurance": {"security": 6, "software": 1},
    r"mathematics|financial engineering|applied math": {"quant": 3, "data": 3},
    r"finance|accounting|economics": {"finance": 6, "business": 2},
    r"business administration|management information systems|\bbba\b": {"business": 5, "operations": 2, "finance": 1},
    r"marketing|communications|journalism|advertising": {"marketing": 6},
    r"supply chain management|operations management": {"operations": 6},
    r"biology|biochemistry|chemistry|neuroscience|biomedical|public health|nursing": {"science": 7},
    r"graphic design|industrial design|human-computer interaction|interaction design": {"design": 6},
    r"political science|pre-law|public policy|criminal justice": {"legal": 5},
    r"human resources|organizational psychology": {"people": 5},
}
_DEGREE_LINE = re.compile(r"\b(?:bachelor|master|b\.?s\.?c?|b\.?a|b\.?eng|m\.?s\.?c?|ph\.?d|major|degree|minor|university|college)\b", re.I)


@lru_cache(maxsize=20000)
def title_families(title, category=""):
    fams = {f for f, rx in _TITLE_RE.items() if rx.search(title)}
    if not fams and category in _CATEGORY:
        fams = {_CATEGORY[category]}
    return frozenset(fams)


_EDU_HEAD = re.compile(r"\W*(?:education|academics?|academic background)\b[^.]{0,30}$", re.I)
_OTHER_HEAD = re.compile(r"\W*(?:(?:work|professional|relevant|research|technical|leadership|volunteer) )?(?:experience|employment|"
                         r"projects|skills|activities|leadership|awards|honors|certifications|publications|interests|summary)\b[^.,]{0,25}$", re.I)
# Other people's degrees: "assisted a PhD candidate", "mentored by Master's students"
_OTHERS = re.compile(r"\b(?:an?|the|by|with|to|under|for|of|\d+|several|two|three)\s+(?:[a-z]+\s+)?(?:ph\.?\s?d\.?|doctoral|master'?s|mba)\s+"
                     r"(?:students?|candidates?|researchers?|advis[eo]rs?|mentors?)|"
                     r"\b(?:ph\.?\s?d\.?|doctoral|master'?s|mba)\s+(?:students|candidates|researchers|advis[eo]rs?|mentors?)\b|\bscrum master\b", re.I)


def _education(text):
    """The Education section if the resume has one, else everything."""
    out, inside = [], False
    for line in text.splitlines():
        if _EDU_HEAD.match(line):
            inside = True
        elif inside and _OTHER_HEAD.match(line):
            inside = False
        elif inside:
            out.append(line)
    found = "\n".join(out)
    return found if _DEGREE_LINE.search(found) else text


def detect_degree(text):
    text = _OTHERS.sub(" ", _education(text.replace("\u2019", "'")))
    if re.search(r"\bph\.?\s?d\b|doctor of philosophy|doctoral (?:student|candidate)", text, re.I):
        return "PhD"
    if re.search(r"\b[Mm]aster(?:['’]?s)?(?: of| in| degree|['’]s)\b|\bM\.S\.|\bMSc\b|\bM\.?Eng\b|\bMS in\b", text):
        return "Master's"
    if re.search(r"\bMBA\b", text):
        return "MBA"
    if re.search(r"\bassociate(?:'|’)?s? (?:of|degree|in (?:science|arts))", text, re.I) and \
            not re.search(r"bachelor", text, re.I):
        return "Associate's"
    return "Bachelor's"


def detect_affinity(text, skills):
    """How strongly the resume points at each role family, 0..1."""
    pts = dict.fromkeys(FAMILIES, 0.0)
    for s in skills:
        for f in SKILLS.get(s, []):
            pts[f] += 1 / len(SKILLS[s])
    lines = text.splitlines()
    edu = "\n".join(" ".join(lines[max(0, i - 1):i + 2]) for i, l in enumerate(lines) if _DEGREE_LINE.search(l))
    for rx, boosts in _MAJORS.items():
        if re.search(rx, edu, re.I):
            for f, n in boosts.items():
                pts[f] += n
    top = max(pts.values())
    return {f: round((p / top) ** 0.7, 3) if top else 0.0 for f, p in pts.items()}


_ROMAN = {"PhD": r"ph\.?\s?d|doctoral", "MBA": r"\bmba\b", 
          # "MS" is also Mississippi and Microsoft, so it needs a degree beside it
          "Master's": r"master'?s|\b(?:bs|ba|b\.s\.|phd|ph\.d\.?)\s*(?:/|or|and|&)\s*ms\b|\bms\s*(?:/|or|and|&)\s*(?:ph\.?d|mba|meng)|"
                      r"(?<!, )\bms (?:students?|candidates?|degree|level|in)\b|\(ms\)"}


def degree_fits(degree, job):
    wanted = set(job["degrees"])
    if not wanted:
        wanted = {d for d, rx in _ROMAN.items() if re.search(rx, job["title"], re.I)}
        if re.search(r"bachelor|undergrad|\bbs\b", job["title"], re.I):
            wanted.add("Bachelor's")
    return not wanted or degree in wanted


@lru_cache(maxsize=20000)
def _job_skills(title, description):
    return frozenset(extract_skills(title)), frozenset(extract_skills(description))


def score(job, profile):
    """Return {score, estimated, matched, missing, families, degree_ok}.

    With a description: 50% skills, 40% role, 10% baseline. Without one we only know the
    title, so the score is capped at 65 and flagged as an estimate.
    """
    mine = set(profile["skills"])
    in_title, in_desc = _job_skills(job["title"], job["description"])
    wanted = in_title | in_desc
    matched, missing = wanted & mine, wanted - mine
    fams = title_families(job["title"], job["category"])
    role = max((profile["affinity"].get(f, 0) for f in fams), default=0.35)
    if job["description"] and wanted:
        w = lambda s: sum(2 if x in in_title else 1 for x in s)
        # Ads list alternatives ("Java, C++ or Go"), so most of the list is a full match.
        # The +2 keeps ads naming only one or two skills from scoring as a sure thing.
        skill = min(1.0, 1.5 * w(matched) / (w(wanted) + 2))
        value, estimated = 0.5 * skill + 0.4 * role + 0.1, False
    else:
        value, estimated = min(0.65, 0.55 * role + 0.05 * min(2, len(matched))), True
    ok = degree_fits(profile["degree"], job)
    if not ok:
        value *= 0.5
    return {"score": round(100 * value), "estimated": estimated, "matched": sorted(matched),
            "missing": sorted(missing), "families": sorted(fams), "degree_ok": ok}
