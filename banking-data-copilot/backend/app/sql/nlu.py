"""Rule-based question understanding. Deterministic, free, and honest about what it did not use:
every content word that no rule consumed is returned so the answer can disclose it."""
import re
from datetime import date, timedelta

from app.sql.compiler import add_months
from app.sql.intent import Filter, Intent
from app.sql.semantic import DIMENSIONS, METRICS, supports

SUGGESTIONS = [
    "What was our total transaction volume last month?", "Which customer segments have the highest credit card spending?",
    "Which branches have declining deposits?", "What is the customer churn rate?", "Which loan categories have the highest default rates?",
    "What factors are driving the decline in deposits?",
]

# (pattern, metric keys). Order matters: specific phrases first.
STRONG = [
    (r"(credit )?card (transaction|purchase)s? (count|numbers?)|number of (credit )?card (transactions|purchases)", ["card_transactions"]),
    (r"average (credit )?card (purchase|transaction|spend(ing)?|ticket)( value| size| amount)?", ["avg_card_purchase"]),
    (r"(credit )?card (spend(ing)?|volumes?|expenditure|transaction (volume|value|amount)s?|purchase (volume|value|amount)s?)|spend(ing)? on (credit )?cards?", ["card_spend"]),
    (r"(credit )?card (transactions?|purchases?|activity)", ["card_transactions"]),
    (r"(credit )?card usage", ["card_spend", "card_transactions"]),
    (r"(credit |card |credit card )?utili[sz]ation( rate)?s?", ["card_utilisation"]),
    (r"(average |mean )?credit limits?", ["avg_credit_limit"]),
    (r"(number of|how many|total|active) (active )?(credit )?cards", ["card_count"]),
    (r"(transaction |payment )?fail(ure|ed)( transaction| payment)?s?( rate)?s?", ["failure_rate"]),
    (r"fee (income|revenue)s?|(bank |account )?fees( collected| charged)?", ["fee_income"]),
    (r"(average|mean|typical) (transaction|payment)( value| size| amount)?s?|transaction size", ["avg_transaction"]),
    (r"(number of|how many|count of|total number of) (transactions|payments)|(transaction|payment) (count|number)s?", ["transaction_count"]),
    (r"(transaction|payment)s? (volume|value|amount)s?|(volume|value|amount) of (all )?(transactions|payments)", ["transaction_volume", "transaction_count"]),
    (r"(customer |consumer )?(spend(ing)?|expenditure)( behaviou?r)?", ["card_spend"]),
    (r"(loan |mortgage |credit )?(default|bad loan) (rate|ratio|percentage)s?|rates? of (loan )?defaults?|(how risky|riskiest|risky)", ["default_rate"]),
    (r"(number of|how many|count of) (loan )?defaults|defaulted loans|(number of|how many) loans (have |are )?(in )?default(ed)?|loan defaults|defaults", ["default_count"]),
    (r"(loan )?(delinquen\w+|past due|arrears|late payments?)( rate)?s?", ["delinquency_rate"]),
    (r"(loans? )?disburse(ments?|d)( amount| volume)?s?|new lending|lending volumes?|loan originations?|loans? originated", ["loan_disbursements"]),
    (r"(average|mean|typical) (loan|mortgage) (size|amount|principal|value)s?|(average|mean) size of loans", ["avg_loan_size"]),
    (r"(average |mean )?(loan )?interest rates?|(average|mean) loan rates?", ["avg_loan_rate"]),
    (r"(outstanding|total) (loan )?(balance|loan|debt)s?( balances?| outstanding| amount)?|loan (portfolio|book|balances?|exposure)( size)?|loans? outstanding", ["loan_outstanding"]),
    (r"(number of|how many|count of) loans|loan counts?|loans issued", ["loan_count"]),
    (r"net (deposit )?(flow|inflow)s?( of deposits)?|net deposits", ["net_deposit_flow"]),
    (r"(deposit )?(outflow|withdrawal volume)s?( of deposits| from deposits)?", ["deposit_outflow"]),
    (r"(deposit )?inflows?( of deposits| into deposits)?", ["deposit_inflow"]),
    (r"(average|mean) (account )?balances?( per account)?", ["avg_account_balance"]),
    (r"(total |customer )?deposits?( account)?( balance| growth| base| volume)?s?", ["deposit_balance"]),
    (r"(annual |yearly |customer |our )*(churn|attrition)( rate| ratio| percentage)s?|(rate|percentage|share) of (customer )?churn", ["churn_rate"]),
    (r"(number of|how many|count of) (customers )?(have )?(churned|left)( customers)?|churned customers|lost customers|customers (lost|who left)|customer losses", ["churned_customers"]),
    (r"(customer )?(churn|attrition)", ["churn_rate"]),
    (r"(new|joined|acquired) customers|customers (joined|acquired)|customer (acquisition|growth)s?", ["new_customers"]),
    (r"(average |mean )?(annual |yearly |customer )?incomes?", ["avg_income"]),
    (r"(average |mean )?(customer )?credit scores?", ["avg_credit_score"]),
    (r"(average |mean )?(customer )?satisfaction( score| rating)?s?", ["avg_satisfaction"]),
    (r"(number of|how many|count of|total|active|open) (active |open )?(customers|clients)|customer (count|base|numbers?)", ["customer_count"]),
    (r"(number of|how many|count of|total|active|open) (active |open |bank )?accounts|account (count|number)s?", ["account_count"]),
]
WEAK = [  # used only when no strong phrase matched
    (r"transactions|payments", ["transaction_volume", "transaction_count"]), (r"loans?|lending|mortgages?", ["loan_count"]),
    (r"(credit )?cards", ["card_count"]), (r"accounts", ["account_count"]), (r"customers|clients", ["customer_count"]), (r"balances?", ["deposit_balance"]),
]
DIM_WORDS = [
    (r"(customer |client )?segments?", "segment"), (r"(loan|credit|lending) (categor(y|ies)|types?|products?|kinds?)|types? of (loan|credit)s?", "loan_type"),
    (r"loan status(es)?", "loan_status"), (r"account types?|types? of accounts?|deposit types?", "account_type"), (r"card (types?|tiers?|products?)|types? of (credit )?cards?", "card_type"),
    (r"branch types?|(urban|city) (and|vs|versus|or) rural", "branch_type"), (r"(top |which |by |per |each |across |all |individual |our )+(the )?branch(es)?|branch(es)? (performance|ranking)|branchwise|branches", "branch"),
    (r"regions?|regional(ly)?", "region"), (r"cit(y|ies)", "city"), (r"genders?|sex", "gender"), (r"occupations?|professions?|jobs?", "occupation"),
    (r"(by )?age (bands?|groups?|brackets?|ranges?)|by age|ages", "age_band"), (r"(by )?credit (score )?(band|tier|bucket)s?|by credit scores?", "credit_band"),
    (r"digital(ly)? (and|vs|versus|or) non[- ]digital|digital (use|usage|activity|adoption|status)", "digital"),
    (r"(transaction|payment) types?|types? of (transaction|payment)s?", "transaction_type"), (r"((merchant|spend(ing)?|payment|purchase|transaction) )?categor(y|ies)", "category"),
    (r"((payment|transaction) )?channels?", "channel"), (r"((which|top|best|biggest|largest) (\d+ )?|by |individual )(customers|customer|clients)\b(?! segment)", "customer"), (r"by product|which products|products", "product"),
]
MONTHS = {m: i + 1 for i, m in enumerate("january february march april may june july august september october november december".split())}
MRE = "(" + "|".join([*MONTHS, "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sept", "sep", "oct", "nov", "dec"]) + ")"
NUM = {w: i + 1 for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split())}
STOP = set("""a an the of in on at to for from by with and or our we us me my i is are was were be been do does did has have had what which who how many much show give tell list display find get
compare comparison versus vs please can could would you your there this that these those it its them they total overall all each every per across between than as over time trend trends trending bank banks banking
highest lowest most least top bottom best worst largest biggest smallest high low higher lower rank ranked ranking sort sorted order now also only just then same instead about chart graph plot table bar line pie data report number numbers count
performance performing value values amount amounts customer customers client clients split breakdown break down broken distribution share mix rate rates month months monthly year years yearly annual annually quarter quarterly current currently today recent recently
identify analyse analyze analysis explain look see want need know any some far during within so it's what's let let's more less changed change changes changing level levels average mean group grouped portfolio volume use generate create make download pdf provide summarise summarize summary against
transaction transactions loan loans account accounts card cards credit deposit deposits type types behaviour behavior pattern patterns detail details dollar dollars usd result results answer question first last previous next one ones into when where will should main key across their""".split())


def _num(s: str) -> int:
    return int(s) if s.isdigit() else NUM[s]


class Parser:
    def __init__(self, as_of: date, branches: list[str], cities: list[str]):
        self.as_of = as_of
        self.next_month = (as_of + timedelta(days=1)) if (as_of + timedelta(days=1)).day == 1 else as_of.replace(day=1)
        self.branches, self.cities = branches, cities

    # Small helpers that blank out matched text, so leftovers can be reported
    def _take(self, pat: str, sub: bool = True):
        m = re.search(rf"\b(?:{pat})\b", self.text)
        if m and sub:
            self.text = self.text[: m.start()] + " " * (m.end() - m.start()) + self.text[m.end():]
        return m

    def parse(self, question: str, previous: Intent | None = None) -> Intent:
        q = question.strip()
        low = re.sub(r"\s+", " ", q.lower().replace("’", "'"))
        early = self._special(q, low)
        if early:
            return early
        self.text = re.sub(r"[?!,;:\"]|\.(?!\d)", " ", low)
        it = Intent()
        it.wants_report = bool(re.search(r"\b(pdf|report)\b", low))
        self._chart(it)
        self._baseline(it)
        self._time(it)
        self._amount(it)
        special = self._kind(it)
        self._filters(it)
        if special != "distribution":
            self._dimensions(it)
        self._metrics(it, special)
        self._ranking(it, low)
        it.unused_words = self._leftovers()
        it.is_followup = self._merge(it, previous, low)
        self._finish(it)
        return it

    def _special(self, q: str, low: str) -> Intent | None:
        if re.match(r"\s*(select\b|with\s+\w+\s+as\s*\(|(insert\s+into|delete\s+from|drop\s+(table|view|database|schema|index)|truncate|alter\s+table|create\s+(table|view)|grant|pragma|attach)\b|update\s+\w+\s+set\b)", low):
            return Intent(kind="sql", raw_sql=q, confidence=1)
        if re.match(r"(please |can you |could you )*(delete|truncate|insert|update|alter|erase|modify|wipe|drop (the |all )?\w+ (table|record|row|data)s?|remove (all |the )?(customer|account|loan|record|row|data)s?)\b", low):
            return Intent(kind="refuse", confidence=1, message="This copilot is read-only. It can query data but cannot add, change or delete records.")
        if re.search(r"\b(e-?mails?( address(es)?)?|phone( number)?s?|home address(es)?|date of birth|birth ?dates?|(first|last|full|customer) names?|names of (the |our )?(\w+ )?customers|passwords?|ssn|card numbers?)\b", low):
            return Intent(kind="refuse", confidence=1, message="Personal details such as names, contact data and birth dates are restricted. I can answer with customer IDs or grouped figures instead.")
        return None

    def _chart(self, it):
        m = self._take(r"(?:as|in|with|using|into)?\s*(?:a |an )?(pie|bar|line|scatter|histogram|heat ?map|table)(?: chart| graph| plot)?")
        if m:
            it.chart = m[1].replace(" ", "")
        elif self._take(r"(?:percentage |proportional )?(?:share|mix|composition|proportions?) (?=of|by)"):
            it.chart = "pie"

    def _baseline(self, it):
        if self._take(r"(?:(?:compared?|comparison|versus|vs|against|with|to|and)\s+)*(?:them |it |that |this |those )?(?:(?:with|to|versus|vs|against|and)\s+)?(?:the |same (?:period|month|quarter|time) )?(?:previous|prior|last|preceding) year(?:'s)?") if re.search(r"\b(compar\w+|vs|versus|against)\b", self.text) else None:
            it.kind, it.baseline = "compare", "previous_year"
        elif self._take(r"year[- ]over[- ]year|year[- ]on[- ]year|yoy|(?:compared?|versus|vs|against) (?:to |with )?a year (?:ago|earlier)"):
            it.kind, it.baseline = "compare", "previous_year"
        elif re.search(r"\b(compar\w+|vs|versus|against)\b", self.text) and self._take(r"(?:with |to |versus |vs |against )?(?:the )?(?:previous|prior|preceding) (?:period|month|quarter)|(?:with|to|versus|vs|against) (?:the )?month before") or self._take(r"month[- ]over[- ]month|month[- ]on[- ]month|quarter[- ]over[- ]quarter|\bmom\b|\bqoq\b"):
            it.kind, it.baseline = "compare", "previous_period"

    def _set(self, it, start, end, label):
        it.start, it.end, it.time_label = start, end, label

    def _month(self, name: str, year: str | None) -> date:
        k = next(i for m, i in MONTHS.items() if m.startswith(name[:3]))
        if year:
            return date(int(year), k, 1)
        d = date(self.as_of.year, k, 1)
        return d if d <= self.as_of else date(self.as_of.year - 1, k, 1)

    def _time(self, it):
        nm, y = self.next_month, self.as_of.year
        m = self._take(rf"(?:between|from) {MRE}(?: (20\d\d))? (?:and|to|until|through) {MRE}(?: (20\d\d))?")
        if m:
            e = self._month(m[3], m[4])
            s = self._month(m[1], m[2] or m[4])
            if s > e:
                s = date(s.year - 1, s.month, 1)
            self._set(it, s, add_months(e, 1), f"{s:%b %Y} to {e:%b %Y}")
        elif m := self._take(rf"since {MRE}(?: (20\d\d))?"):
            s = self._month(m[1], m[2])
            self._set(it, s, nm, f"since {s:%b %Y}")
        elif m := self._take(r"since (20\d\d)"):
            self._set(it, date(int(m[1]), 1, 1), nm, f"since {m[1]}")
        elif m := self._take(r"(?:in |for |during )?(?:the )?(?:last|past|previous|recent) (\d+|" + "|".join(NUM) + r") (day|week|month|quarter|year)s?"):
            n, u = _num(m[1]), m[2]
            if u in ("day", "week"):
                e = self.as_of + timedelta(days=1)
                self._set(it, e - timedelta(days=n * (7 if u == "week" else 1)), e, f"last {n} {u}s")
            else:
                self._set(it, add_months(nm, -n * {"month": 1, "quarter": 3, "year": 12}[u]), nm, f"last {n} {u}{'s' * (n > 1)}")
        elif m := self._take(r"(?:in |for |during )?q([1-4]) ?(20\d\d)?"):
            s = date(int(m[2]) if m[2] else y, int(m[1]) * 3 - 2, 1)
            if s > self.as_of:
                s = date(s.year - 1, s.month, 1)
            self._set(it, s, add_months(s, 3), f"Q{m[1]} {s.year}")
        elif self._take(r"(?:in |for |during |over )?(?:the )?(?:last|previous|past|latest|most recent|this|current) month"):
            s = add_months(nm, -1)
            self._set(it, s, nm, f"{s:%B %Y}")
        elif self._take(r"(?:in |for |during |over )?(?:the )?(?:last|previous|past) quarter"):
            e = date(nm.year, (nm.month - 1) // 3 * 3 + 1, 1)
            s = add_months(e, -3)
            self._set(it, s, e, f"Q{(s.month + 2) // 3} {s.year}")
        elif self._take(r"(?:in |for |during )?(?:the )?(?:this|current) quarter"):
            s = date(self.as_of.year, (self.as_of.month - 1) // 3 * 3 + 1, 1)
            self._set(it, s, nm, f"Q{(s.month + 2) // 3} {s.year} to date")
        elif self._take(r"(?:in |for |during |over )?(?:the )?past year|(?:in |over )?the last year|trailing twelve months|ttm"):
            self._set(it, add_months(nm, -12), nm, "last 12 months")
        elif self._take(r"(?:in |for |during )?(?:last|previous) year"):
            self._set(it, date(y - 1, 1, 1), date(y, 1, 1), str(y - 1))
        elif self._take(r"(?:in |for |during |so far )?(?:this|current) year(?: to date| so far)?|year to date|ytd"):
            self._set(it, date(y, 1, 1), nm, f"{y} to date")
        elif m := self._take(rf"(?:in |for |during )?{MRE} (20\d\d)|(?:in|for|during) {MRE}"):
            s = self._month(m[1] or m[3], m[2])
            self._set(it, s, add_months(s, 1), f"{s:%B %Y}")
        elif m := self._take(r"(?:in|for|during) (20\d\d)|(20[12]\d)"):
            s = date(int(m[1] or m[2]), 1, 1)
            self._set(it, s, min(date(s.year + 1, 1, 1), max(nm, add_months(s, 1))), str(s.year))
        elif self._take(r"all[- ]time|ever|entire history|since inception"):
            self._set(it, date(2010, 1, 1), nm, "all history")
        for pat, g in ((r"monthly|month by month|(?:by|per|each|every) month", "month"), (r"quarterly|(?:by|per|each|every) quarter", "quarter"),
                       (r"yearly|annually|(?:by|per|each|every) year", "year"), (r"over time|trends?|trending|histor(?:y|ical(?:ly)?)|time series|evol(?:ve|ved|ution)", "month")):
            if self._take(pat):
                it.grain = it.grain or g

    def _amount(self, it):
        num = r"\$?([\d,]+(?:\.\d+)?) ?(k|m|thousand|million)?"
        for attr, words in (("min_amount", "above|over|more than|greater than|exceeding|at least"), ("max_amount", "below|under|less than|smaller than|at most")):
            m = self._take(rf"(?:{words}) {num}(?: dollars| usd)?")
            if m:
                setattr(it, attr, float(m[1].replace(",", "")) * {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6}.get(m[2], 1))

    def _kind(self, it) -> str | None:
        if self._take(r"distribution of|histogram of") or it.chart == "histogram":
            for pat, f in ((r"(?:customer )?credit scores?", "credit_score"), (r"(?:customer |annual )*incomes?", "annual_income"), (r"(?:customer )?ages?(?! group)", "age"), (r"satisfaction(?: scores?)?", "satisfaction"),
                           (r"(?:credit )?(?:card )?(?:transaction|purchase|spend(?:ing)?)s?(?: amounts?| values?| sizes?)?", "card_purchase"), (r"loan (?:amount|size|principal)s?|loans", "loan_amount"), (r"(?:account )?balances?", "account_balance")):
                if self._take(pat):
                    it.kind, it.field = "distribution", f
                    return "distribution"
        if self._take(r"(?:unusual|suspicious|anomalous|abnormal|strange|fraudulent|irregular)(?: (?:card|credit card))?(?: (?:transaction|spending|payment|activity|purchase|behaviou?r)s?)?(?: patterns?| activity)?|(?:transaction |spending )?(?:anomal(?:y|ies)|outliers?|fraud)(?: in (?:card )?(?:transactions|spending))?"):
            it.kind = "anomaly"
        elif self._take(r"(?:customer )?life ?time values?|\bclv\b|\bltv\b"):
            it.kind, it.metrics = "profitability", ["clv"]
        elif self._take(r"(?:most |least |more |less )?(?:profitab(?:le|ility)|profits?|contribution margins?|margins?|revenues?)(?: per customer)?"):
            it.kind = "profitability"
        elif self._take(r"(?<!by )(?:digital|mobile|online)(?: banking)? (?:adoption|penetration|uptake)(?: rates?)?|(?:share|percentage|proportion) of (?:digital(?:ly active)?|online) customers"):
            it.metrics = ["digital_share"]
        elif self._take(r"products? (?:adoption|penetration|uptake|holdings?)|products? per customer|cross[- ]?sell(?:ing)?|(?<!digital )adoption(?: rates?)?|(?:most )?popular products?"):
            it.kind = "adoption"
        elif self._take(r"(?:what |which )?(?:factors?|drivers?|reasons?|causes?)(?: (?:is|are|of|behind|for))*(?: driving| causing| explaining)?|why(?: (?:is|are|did|do|have|has|that|so))*|driving|root causes?"):
            it.kind = "drivers"
        down = self._take(r"declin(?:e|ed|es|ing)|decreas(?:e|ed|es|ing)|drop(?:s|ped|ping)?|fall(?:s|en|ing)?|fell|shrink(?:ing)?|losing|reduc(?:ed|ing|tion)|down(?= over| since|$)|gone down")
        up = None if down else self._take(r"grow(?:ing|n|th|s)?|grew|increas(?:e|ed|es|ing)|ris(?:e|en|ing)|rose|improv(?:ed|ing|ement)")
        if down or up:
            it.direction = "decline" if down else "growth"
            it.kind = "compare" if it.kind == "metric" else it.kind
        elif it.kind == "metric" and not it.grain and self._take(r"net changes?|chang(?:e|es|ed|ing)(?! (?:it|this|that|the|to)\b)"):
            it.kind = "compare"
            self._take(r"net(?! (?:deposit )?(?:flow|inflow)|[ ]deposits)")
        return None if it.kind in ("metric", "compare") else it.kind

    def _filters(self, it):
        def add(dim, val, start):
            before = self.text[max(0, start - 24):start]
            ex = bool(re.search(r"(excluding|except( for)?|without|other than|not( including)?)( the)?\s*$", before))
            f = next((f for f in it.filters if f.dimension == dim and f.exclude == ex), None)
            if f:
                f.values.append(val)
            else:
                it.filters.append(Filter(dimension=dim, values=[val], exclude=ex))

        for name in sorted(self.branches, key=len, reverse=True):
            if m := self._take(re.escape(name.lower()) + "(?: branch)?"):
                add("branch", name, m.start())
        for name in self.cities:
            if m := self._take(re.escape(name.lower())):
                add("city", name, m.start())
        self._take(r"(?:urban|city) (?:and|vs|versus|or) rural(?: branches)?") and it.dimensions.append("branch_type")
        rules = [("loan_type", r"{}(?=(?:,? (?:and|or|vs|versus) \w+)? (?:loan|lending))", {"Personal": "personal", "Auto": "auto|car|vehicle", "Business": "(?<!small )business|commercial", "Education": "education|student", "Home": "home|housing"}),
                 ("loan_type", "{}", {"Home": "mortgages?"}),
                 ("card_type", r"{}(?=(?:,? (?:and|or|vs|versus) \w+)? (?:credit )?card)", {"Classic": "classic", "Gold": "gold", "Platinum": "platinum", "Business": "(?<!small )business"}),
                 ("segment", "{}(?: (?:segment|customer|client)s?)?", {"Mass Market": "mass[- ]market", "Affluent": "affluent", "Private": "private(?: banking)?", "Student": "students?", "Small Business": "small[- ]business(?:es)?|smes?"}),
                 ("account_type", "{}(?: accounts?)?", {"Term Deposit": "(?:term|fixed)[- ]deposits?", "Savings": "savings?", "Checking": "checking|current accounts?"}),
                 ("region", r"(?:the )?{}(?:ern)?(?: region)?", {"North": "north", "South": "south", "East": "east", "West": "west", "Central": "central"}),
                 ("branch_type", "{}(?= branch|$)", {"Suburban": "suburban", "Urban": "urban", "Rural": "rural"}),
                 ("gender", "{}(?: customers?)?", {"Female": "females?|women", "Male": "males?|men"}),
                 ("digital", "{}(?: customers?| users?)?", {"Non-digital": "non[- ]digital", "Digital": "digital(?:ly active)?"}),
                 ("channel", "{}(?: channel| banking)?", {"Mobile": "mobile", "Online": "online", "ATM": "atms?", "POS": "pos|point of sale"}),
                 ("category", "{}", {"Groceries": "grocer(?:y|ies)", "Dining": "dining|restaurants?", "Fuel": "fuel|gas(?:oline)?", "Shopping": "shopping", "Travel": "travel", "Healthcare": "healthcare|medical", "Entertainment": "entertainment", "Utilities": "utilit(?:y|ies)", "Insurance": "insurance"}),
                 ("transaction_type", "{}", {"Transfer": "transfers", "Bill Payment": "bill payments?", "Withdrawal": "withdrawals?(?! volume)", "Salary": "salar(?:y|ies)(?: credits?| payments?)?"})]
        for dim, tpl, vals in rules:
            if dim in ("digital",) and re.search(r"digital(ly)? ((and|vs|versus|or) non|use|usage|activity|adoption|status)", self.text):
                continue
            for val, pat in vals.items():
                if m := self._take(tpl.format(f"(?:{pat})")):
                    add(dim, val, m.start())
        for f in it.filters:
            if f.exclude:
                self._take(r"excluding|except(?: for)?|without|other than|not(?: including)?")

    def _dimensions(self, it):
        for pat, dim in DIM_WORDS:
            if self._take(pat) and dim not in it.dimensions:
                it.dimensions.append(dim)
        for f in it.filters:  # "compare North and South" implies a split by region
            if len(f.values) > 1 and not f.exclude and f.dimension not in it.dimensions:
                it.dimensions.append(f.dimension)

    def _metrics(self, it, special):
        if special in ("anomaly", "distribution", "adoption"):
            return
        if special == "profitability":
            it.metrics = it.metrics or ["contribution_margin"]
            return
        found, self.strong = list(it.metrics), True
        for pat, keys in STRONG:
            if self._take(pat):
                found += [k for k in keys if k not in found]
        if not found:
            self.strong = False
            implied = {"account_type": ["deposit_balance"], "loan_type": ["loan_count"], "loan_status": ["loan_count"], "card_type": ["card_count"]}
            for pat, keys in WEAK:
                if self._take(pat):
                    found = list(keys)
                    break
            for f in it.filters:
                if f.dimension in ("transaction_type", "channel") and not found:
                    found = ["transaction_volume", "transaction_count"]
                elif f.dimension == "category" and not found:
                    found = ["card_spend"]
            for d in [*it.dimensions, *(f.dimension for f in it.filters)]:
                found = found or implied.get(d, [])
        it.metrics = found[:4]
        # "Average deposits" has no governed definition, so say that a total is shown instead of staying silent
        if found and not any(METRICS[k].den for k in it.metrics) and self._take(r"average|avg|mean"):
            it.notes.append(f"No average is defined for {METRICS[found[0]].label.lower()}, so the total is shown.")

    def _ranking(self, it, low):
        if m := re.search(r"\b(top|bottom|best|worst|highest|lowest|largest|biggest|first|which|what)\s+(\d+|" + "|".join(NUM) + r")\b", low):
            it.limit = min(_num(m[2]), 100)
            self.text = self.text.replace(m[0], " " * len(m[0]))
        good_down = bool(it.metrics) and it.metrics[0] in METRICS and METRICS[it.metrics[0]].good == "down"
        if re.search(r"\b(lowest|least|bottom|smallest|fewest|minimum)\b", low):
            it.order = "asc"
        elif re.search(r"\b(worst|weakest|under-?performing)\b", low):
            it.order = "desc" if good_down else "asc"
        elif re.search(r"\b(best|strongest)\b", low):
            it.order = "asc" if good_down else "desc"
        elif re.search(r"\b(highest|most|top|largest|biggest|maximum|riskiest)\b", low):
            it.order = "desc"

    def _leftovers(self) -> list[str]:
        words = re.findall(r"[a-z][a-z'-]+", self.text)
        return list(dict.fromkeys(w for w in words if w not in STOP and w.rstrip("s") not in STOP and len(w) > 2))

    def _merge(self, it: Intent, prev: Intent | None, low: str) -> bool:
        """Fill gaps from the previous question when this one refers back to it."""
        if not prev or prev.kind in ("clarify", "refuse", "sql"):
            return False
        refers = bool(re.search(r"\b(them|those|that|it|same|instead|this|these)\b|^(and|now|what about|how about|only|just|also|compare|break|split|by|show (me )?(it|that|them)|as an?|for|in|why)\b", low))
        own_kind = it.kind in ("anomaly", "profitability", "adoption", "distribution")
        gave = bool(it.dimensions or it.filters or it.start or it.grain or it.chart or it.order or it.limit or it.baseline or it.direction or it.min_amount or it.max_amount or it.wants_report or it.kind == "drivers")
        has_metric = bool(it.metrics) or own_kind
        if has_metric and not refers or not has_metric and (not gave or it.unused_words and not refers):
            return False
        switched = has_metric and not (it.kind == "drivers" and not self.strong)
        if switched and not re.match(r"(and |now |what about|how about|same|also)", low) and not re.search(r"\b(same|them|those|these)\b", low):
            return False
        if not switched:
            it.metrics = list(prev.metrics)
            if prev.kind in ("profitability", "adoption", "anomaly", "distribution") and it.kind == "metric":
                it.kind, it.field = prev.kind, prev.field
            elif it.kind == "metric" and prev.kind == "compare" and not it.grain and not it.start:
                it.kind, it.baseline, it.direction = "compare", prev.baseline, prev.direction
            elif it.kind == "metric" and prev.kind == "drivers" and not it.dimensions:
                it.kind, it.baseline, it.direction = "drivers", prev.baseline, prev.direction
        if not it.start and prev.start and not (switched and prev.time_assumed):
            it.start, it.end, it.time_label, it.time_assumed = prev.start, prev.end, prev.time_label, prev.time_assumed
        if not it.dimensions and it.kind != "drivers":
            it.dimensions = [d for d in prev.dimensions if not (it.metrics and it.metrics[0] in METRICS) or supports(it.metrics[0], d)]
            if not it.grain and prev.grain:
                it.grain = prev.grain
        elif it.dimensions and not it.grain and prev.grain and re.search(r"\b(also|by|split|break)\b", low) and not it.order:
            it.grain = prev.grain
        for f in prev.filters:
            same = any(g.dimension == f.dimension for g in it.filters) or f.dimension in it.dimensions
            if not same and (not it.metrics or it.metrics[0] not in METRICS or supports(it.metrics[0], f.dimension)):
                it.filters.append(f)
        it.order = it.order or (prev.order if not it.grain else None)
        it.min_amount, it.max_amount = it.min_amount or prev.min_amount, it.max_amount or prev.max_amount
        return True

    def _finish(self, it: Intent):
        """Apply defaults, check the combination makes sense and set the confidence."""
        nm = self.next_month
        if it.kind in ("metric", "compare", "drivers") and not it.metrics:
            it.kind = "clarify"
            it.message = "I could not match this to a banking measure I know. Try naming one, such as transaction volume, deposits, default rate, churn rate or card spending."
            return
        if it.kind in ("anomaly",) and not it.start:
            self._set(it, add_months(nm, -12), nm, "last 12 months")
            it.time_assumed = True
        if it.kind == "profitability":
            it.dimensions = it.dimensions or ["segment"]
            if it.start and it.time_label != "last 12 months":
                it.notes.append("Profitability is always calculated for the last 12 months; the period in the question was not used.")
            self._set(it, add_months(nm, -12), nm, "last 12 months")
        if it.kind in ("metric", "compare", "drivers"):
            m = METRICS[it.metrics[0]]
            if it.metrics[0] == "customer_count" and (it.grain or it.kind == "compare" or it.start):
                it.metrics[0], m = "new_customers", METRICS["new_customers"]
                it.notes.append("Customer totals are not stored by month, so this shows new customers by join date.")
            bad = [d for d in it.dimensions if not all(supports(k, d) for k in it.metrics)]
            if bad and len(it.metrics) > 1:  # keep the metrics that can be split as asked
                keep = [k for k in it.metrics if all(supports(k, d) for d in it.dimensions)]
                if keep:
                    it.metrics, bad = keep, []
            bad += [f.dimension for f in it.filters if not all(supports(k, f.dimension) for k in it.metrics)]
            if bad:
                names = ", ".join(dict.fromkeys(DIMENSIONS[d].label.lower() for d in bad))
                it.kind, it.message = "clarify", f"{METRICS[it.metrics[0]].label} is not recorded by {names}, so I cannot split or filter it that way."
                return
            if it.kind == "compare":
                it.metrics = it.metrics[:1]
                if not it.start:
                    n = 12 if it.grain or it.baseline == "previous_year" else 6 if it.direction else 1 if it.baseline == "previous_period" else 12
                    self._set(it, add_months(nm, -n), nm, f"last {n} months" if n > 1 else f"{add_months(nm, -1):%B %Y}")
                    it.time_assumed = True
                it.baseline = it.baseline or ("previous_period" if m.stock else "previous_year")
                if it.grain and (it.end.year - it.start.year) * 12 + it.end.month - it.start.month > 12:
                    it.start, it.time_label = add_months(it.end, -12), f"12 months to {add_months(it.end, -1):%b %Y}"
                    it.notes.append("A year-on-year view lines up 12 months, so the window was shortened.")
                if it.direction and it.grain and not it.dimensions:  # "are deposits growing over time" reads best as a trend
                    it.kind = "metric"
                if it.dimensions:
                    it.grain = None
            if it.kind == "drivers":
                it.metrics = it.metrics[:1]
                if not it.start:
                    self._set(it, add_months(nm, -6), nm, "last 6 months")
                    it.time_assumed = True
                it.baseline = it.baseline or ("previous_period" if m.stock else "previous_year")
                it.dimensions, it.grain = [], None
            if it.kind == "metric" and not it.start and (m.default_months or it.grain) and (m.date or it.metrics[0] == "churn_rate"):
                n = m.default_months or 12
                if it.grain in ("quarter", "year"):
                    n = 24 if it.grain == "quarter" else 36
                self._set(it, add_months(nm, -n), nm, f"last {n} months")
                it.time_assumed = True
        if it.start and it.start > self.as_of:
            it.kind, it.message = "clarify", f"The data ends on {self.as_of:%d %b %Y}, so that period has no records."
            return
        it.confidence = max(0.0, 1.0 - 0.2 * len(it.unused_words) - (0.1 if not getattr(self, "strong", True) and not it.is_followup else 0))
        if it.unused_words:
            it.notes.append("These words were not used: " + ", ".join(it.unused_words) + ".")
