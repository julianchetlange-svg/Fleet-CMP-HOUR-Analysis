"""Build the asset-month cost dataset for the McCoy's YTD cost-per-mile report."""
import sys, json, re
sys.path.insert(0, '.')
import numpy as np
from load import *

NM = 11   # months in the report (Jan–Nov)
M = list(range(1, NM + 1))
MN = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][:NM]
LIFE = {'Truck': 60, 'LD Vehicle': 60, 'Trailer': 60, 'TMFL': 84, 'Forklift': 84, 'Ancillary Fleet': 84}
REG_CLASSES = {'Truck', 'LD Vehicle', 'Trailer'}
TAX_RATE, REG_RATE = 0.000667, 0.0005
notes = []          # data-issue rows for the report

def sc(v):
    """normalize a store code"""
    s = str(v).strip()
    if s in ('', 'nan', 'None'): return None
    s = s.split('.')[0] if re.fullmatch(r'\d+\.0', s) else s
    return s.lstrip('0') or '0'

# ---------------------------------------------------------------- stores
R['store'] = R['Store Number'].map(sc)
stores = {}
for _, r in R.drop_duplicates('store').iterrows():
    stores[r.store] = {'name': r['Store Name'], 'district': r['Store District'] if isinstance(r['Store District'], str) else 'Other'}
prop_raw = pd.read_excel(U + 'cb200497-Propane_2027_by_Location_Month.xlsx', sheet_name='Cost')
prop_raw = prop_raw[prop_raw.Location.notna()].copy()
prop_raw['store'] = prop_raw.Location.map(sc)
for _, r in prop_raw.iterrows():
    stores.setdefault(r.store, {'name': r.Name, 'district': r.District})
SP = pd.read_excel(U + '5000b395-Asset_Spend_Data_2026_11_30_2026_v2.xlsx')   # YTD through 11/30 (replaces the Oct export)
_d = pd.to_datetime(SP['Subcontractor Invoice Transaction Date'], format='mixed')
SP = SP[_d.dt.month <= NM].copy()
SP['store'] = SP['Work Order Store Identifier'].astype(str).str.split(' ').str[0].map(sc)
for code, ident in SP[['store', 'Work Order Store Identifier']].drop_duplicates('store').values:
    stores.setdefault(code, {'name': str(ident).split(' ', 1)[1] if ' ' in str(ident) else str(ident), 'district': 'Other'})
def ensure_store(code):
    if code and code not in stores:
        stores[code] = {'name': f'Location {code}', 'district': 'Other'}

# ---------------------------------------------------------------- sources
F = fuel(); F['acct'] = F['Account Name'].map(sc)
Mi = miles(); Mi['Store'] = Mi['Store'].map(sc)
Mi.loc[~Mi['Store'].astype(str).str.fullmatch(r'\d{1,3}[A-Z]{0,2}'), 'Store'] = None  # telematics groups like 'Sale Pending'
H = hours()
# monthly book depreciation files (month -> file); add more months here as they arrive
BOOK_FILES = {1: ('34178b01-BA_-_McCoys_Asset_Depreciation_Forecast_Fleet_Detail', dict(header=6)),
              2: ('dad2243f-BA_-_McCoys_Asset_Depreciation_Forecast_Fleet_Detail', dict(header=6)),
              3: ('eed968bc-BA_-_McCoys_Asset_Depreciation_Forecast_Fleet_Detail', dict(sheet_name=1)),
              4: ('6f419923-BA_-_McCoys_Asset_Depreciation_Forecast_Fleet_Detail', dict(header=6)),
              5: ('ff2992e1-BA_-_McCoys_Asset_Depreciation_Forecast_Fleet_Detail', dict(header=6)),
              6: ('a79a386a-BA_-_McCoys_Asset_Depreciation_Forecast_Fleet_Detail', dict(header=6)),
              7: ('894bfe85-BA_-_McCoys_Asset_Depreciation_Forecast_Fleet_Detail', dict(header=6)),
              8: ('6a394a7a-BA_-_McCoys_Asset_Depreciation_Forecast_Fleet_Detail', dict(header=6)),   # includes reversal/repost pairs; nets correctly by unit
              9: ('809868e6-BA_-_McCoys_Asset_Depreciation_Forecast_Fleet_Detail', dict(header=6))}
_bk = []
for bm, (p, kw) in BOOK_FILES.items():
    x = pd.read_excel(U + p + '.xlsx', **kw); x = x[x['Asset ID'].notna()].copy(); x['BM'] = bm; _bk.append(x)
D = pd.concat(_bk, ignore_index=True)
D['Unit'] = pd.to_numeric(D['Asset Identifier'], errors='coerce')

BOOKM = {}   # unit -> {book month: amount}
for (u, bm), v in D[D.Unit.notna()].groupby(['Unit', 'BM'])['Depreciation Amount'].sum().items():
    if v > 0.005: BOOKM.setdefault(int(u), {})[bm] = float(v)   # net zero (e.g. disposal reversal) = off the books that month
# October: Business Asset Listing (Oct close) YTD depreciation less the Jan–Sep monthly files
LIST = pd.read_excel(U + 'd3d901db-BA_-_McCoys_Business_Asset_Listing_-_Fleet.xlsx', header=8)
LIST = LIST[LIST['Asset ID'].notna() & LIST['Asset Identifier'].notna()].copy()
LIST['Unit'] = pd.to_numeric(LIST['Asset Identifier'], errors='coerce')
_ytd = LIST.groupby('Unit')['Depreciation YTD'].sum()
_s9 = D[D.Unit.notna()].groupby('Unit')['Depreciation Amount'].sum()
OCT_ADJ = {}   # negative October true-ups
for u, y in _ytd.items():
    if pd.isna(u): continue
    o = float(y) - float(_s9.get(u, 0.0))
    if o > 0.005: BOOKM.setdefault(int(u), {})[10] = o
    elif o < -0.005: OCT_ADJ[int(u)] = o
BMS = sorted({b for v in BOOKM.values() for b in v}); LAST_BM = BMS[-1]
NBV = LIST.groupby('Unit')['Net Book Value (Calculated) for Fiscal Period'].sum().to_dict()
def book_amt(u, m):
    bm = BOOKM.get(u, {})
    if not bm: return 0.0
    prior = [b for b in bm if b <= m]
    return bm[max(prior)] if prior else bm[min(bm)]
def book_end(u):
    # last month the unit is on the books: present in the latest file -> that month; dropped earlier -> month before the next file
    bm = BOOKM.get(u, {})
    if not bm: return None
    last = max(bm)
    if last == LAST_BM: return last
    nxt = min(b for b in BMS if b > last)
    return nxt - 1
D['store'] = D['Cost Center'].astype(str).str.split(' ').str[0].map(sc)
tmpl = pd.read_excel(U + 'c06aef92-Current_Assets_10_31_2026.xlsx', sheet_name=1, header=3)
TMPL = {str(a).strip(): str(b).strip() for a, b in zip(tmpl.iloc[:, 0], tmpl.iloc[:, 1]) if isinstance(a, str)}

# ---------------------------------------------------------------- asset master
A = {}   # id -> dict
roster_ids = set(R['Asset Name'])
for _, r in R.iterrows():
    owned = r['Asset Ownership'] == 'Company Owned'
    cost = r['Asset Original Value'] if pd.notna(r['Asset Original Value']) and r['Asset Original Value'] > 0 else None
    od = pd.to_datetime(r['Asset Date of Origination'])
    A[int(r['Asset Name'])] = dict(id=int(r['Asset Name']), store=r.store, cls=r['Asset Class'], type=r['Asset Template Name'],
        make=r['Asset Manufacturer Name'] if isinstance(r['Asset Manufacturer Name'], str) else '', owned=owned, cost=cost,
        orig=od.strftime('%Y-%m-%d'), status=r['Asset Status'], roster=True, costsrc='Roster' if cost else None)

suffix_cls = {'car': 'LD Vehicle', 'pup': 'LD Vehicle', 'flb': 'Truck', 'ttr': 'Truck', 'vnb': 'Truck', 'conv': 'Truck', 'van': 'LD Vehicle'}
def cls_from_vehicle(v):
    for tok in str(v).lower().split('-'):
        if tok in suffix_cls: return suffix_cls[tok]
    return None

def add_nonroster(uid, cls=None, typ=None):
    if uid in A:
        a = A[uid]
        if a['cls'] is None and cls: a['cls'] = cls
        if not a['type'] and typ: a['type'] = typ
        return
    A[uid] = dict(id=uid, store=None, cls=cls, type=typ or '', make='', owned=True, cost=None, orig='', status='Disposed / not on '+ROSTER_DATE+' roster',
                  roster=False, costsrc=None)

# spend: invoice splitting + exclusions
amt = 'Subcontractor Invoice Total'
SP['dt'] = pd.to_datetime(SP['Subcontractor Invoice Transaction Date'], format='mixed'); SP['Month'] = SP.dt.dt.month
key = ['Subcontractor Invoice Reference Number', amt, 'Work Order ID']
SP['n_assets'] = SP.groupby(key)['Asset Name'].transform('size')
SP['amt'] = SP[amt] / SP['n_assets']
SP['sub'] = SP['Work Order Category Full Path'].str.split(r' \| ').str[-1].str.split(' - ').str[-1]
SP['cat'] = SP['Work Order Category Full Path'].str.split(r' \| ').str[1]
SP['Unit'] = pd.to_numeric(SP['Asset Name'], errors='coerce')
REGTAX_SUBS = {'Registration-Inspection', 'Personal Property Tax', 'Monthly Registration Invoice'}
NONFLEET_CATS = {'Insulation Blower', 'Holtec Saw', 'Ancillary Materials'}
SP['bucket'] = 'asset'
SP.loc[SP['sub'].isin(REGTAX_SUBS), 'bucket'] = 'regtax_excluded'
SP.loc[(SP['bucket'] == 'asset') & (SP['cat'].isin(NONFLEET_CATS) | SP.Unit.isna()), 'bucket'] = 'nonfleet'
split_extra = (SP[amt] - SP['amt']).sum()

for _, r in SP[(SP.bucket == 'asset') & ~SP.Unit.isin(roster_ids)].drop_duplicates('Unit').iterrows():
    add_nonroster(int(r.Unit), TMPL.get(str(r['Asset Template Name']).strip()), r['Asset Template Name'])
SUFFIX_TYPE = {'car': 'Car', 'flb': 'Flatbed', 'ttr': 'Tractor', 'conv': 'Conveyor', 'vnb': 'Van Body', 'pup': 'Pickup', 'van': 'Van'}
def type_from_vehicle(v):
    for tok in str(v).lower().split('-'):
        if tok in SUFFIX_TYPE: return SUFFIX_TYPE[tok]
    return ''
for _, r in Mi[Mi.Unit.notna() & ~Mi.Unit.isin(roster_ids)].drop_duplicates('Unit').iterrows():
    add_nonroster(int(r.Unit), cls_from_vehicle(r.Vehicle), type_from_vehicle(r.Vehicle))
for _, r in F[F.Unit.notna() & ~F.Unit.isin(roster_ids)].drop_duplicates('Unit').iterrows():
    add_nonroster(int(r.Unit), 'Truck' if 'Diesel' in str(r['Product Description']) else 'LD Vehicle')
for _, r in H[~H.Unit.isin(roster_ids)].drop_duplicates('Unit').iterrows():
    add_nonroster(int(r.Unit), 'TMFL' if r.Fleet == 'TMFL' else 'Forklift')
book_cls = lambda c: 'Forklift' if 'Forklift' in c else ('LD Vehicle' if 'Light' in c else 'Truck')
TARP = D.Unit.between(545000, 548999)   # rolling tarp systems / trailer equipment, capitalized separately from the trailer
for _, r in D[D.Unit.notna() & ~D.Unit.isin(roster_ids) & ~TARP].drop_duplicates('Unit').iterrows():
    add_nonroster(int(r.Unit), 'Trailer' if str(int(r.Unit))[:2] in ('48', '53') else book_cls(str(r['Spend Category'])))

# rental / sub units without a unit number (telematics only)
rent = Mi.Unit.isna()
Mi['aid'] = [('RENT:' + str(v)) if r else int(u) for u, v, r in zip(Mi.Unit, Mi.Vehicle, rent)]
for v, s in Mi.loc[rent, ['aid', 'Store']].drop_duplicates('aid').values:
    A[v] = dict(id=v, store=s, cls='Truck', type='Sub / rental unit', make='', owned=False, cost=None, orig='', status='Rental / sub (no unit #)',
                roster=False, costsrc=None)

# store for non-roster units: latest telematics store > fuel account > spend WO store > hours location > book cost center
def latest(df, idcol, storecol, uid):
    x = df[df[idcol] == uid]
    x = x[x[storecol].notna()]
    return x.sort_values('Month')[storecol].iloc[-1] if len(x) else None
H['store'] = H.Location.map(sc)
for uid, a in A.items():
    if a['store'] is None:
        a['store'] = (latest(Mi, 'aid', 'Store', uid) or latest(F, 'Unit', 'acct', uid) or latest(SP, 'Unit', 'store', uid)
                      or latest(H, 'Unit', 'store', uid) or (D.loc[D.Unit == uid, 'store'].iloc[0] if (D.Unit == uid).any() else None) or 'UNK')
    if a['cls'] is None: a['cls'] = 'Truck'
    ensure_store(a['store'])

# ---------------------------------------------------------------- monthly grids
def grid(): return {}
def add(g, aid, m, v):
    g.setdefault(aid, np.zeros(NM))[m - 1] += v

maint, fcard, onsite, propane, dep, reg, tax, mil, hrs = (grid() for _ in range(9))
mil_est, hrs_est = {}, {}
loc_level = {}   # (store, component) -> np array  (costs that cannot be tied to an asset)
def add_loc(store, comp, m, v):
    ensure_store(store)
    loc_level.setdefault((store, comp), np.zeros(NM))[m - 1] += v

# maintenance
for r in SP[SP.bucket == 'asset'].itertuples():
    add(maint, int(r.Unit), r.Month, r.amt)
nonfleet = SP[SP.bucket == 'nonfleet']
# work orders by category (counts by month of first invoice; spend by invoice month)
WO_MAP = {'PM': 'PM', 'Tires': 'Tires', 'DVIR Tires': 'Tires', 'Tire Damage': 'Tires', 'Winch-Out': 'Hauling / towing / winch-out',
          'Hauling/Towing': 'Hauling / towing / winch-out', 'Damages': 'Damage', 'Non Mechanical': 'Other', 'Rental': 'Other'}
SP['wocat'] = SP['sub'].map(WO_MAP).fillna('Repair')
WOA = SP[SP.bucket == 'asset']
wo_first = WOA.groupby(['Unit', 'Work Order ID']).agg(m=('Month', 'min'), cat=('wocat', 'first')).reset_index()
WO_N = {}; WO_D = {}
for r in wo_first.itertuples():
    WO_N.setdefault(int(r.Unit), {}).setdefault(r.cat, [0] * NM)[r.m - 1] += 1
for (u, c, m), v in WOA.groupby(['Unit', 'wocat', 'Month'])['amt'].sum().items():
    WO_D.setdefault(int(u), {}).setdefault(c, [0.0] * NM)[m - 1] += round(float(v), 2)
regtax_ex = SP[SP.bucket == 'regtax_excluded']

# fuel card
g =F[F.Unit.notna()].groupby(['Unit', 'Month'])['Net Cost'].sum()
for (u, m), v in g.items(): add(fcard, int(u), m, v)
gen = F[F.Unit.isna()].groupby(['acct', 'Month'])['Net Cost'].sum()
for (s, m), v in gen.items(): add_loc(s, 'fuel_card', m, v)

# miles (+ gap fill: unit reported in month m-1 and m+1 but not m -> average)
g = Mi.groupby(['aid', 'Month'])['Distance'].sum()
for (u, m), v in g.items(): add(mil, u, m, v)
filled = []
for u, arr in mil.items():
    present = {m for m in M if ((u, m) in g.index)}
    for m in range(2, NM):
        if m not in present and (m - 1) in present and (m + 1) in present:
            arr[m - 1] = (arr[m - 2] + arr[m]) / 2
            mil_est.setdefault(u, set()).add(m); filled.append((u, m, arr[m - 1]))
filled_df = pd.DataFrame(filled, columns=['aid', 'Month', 'Miles'])

# hours
for r in H.itertuples():
    add(hrs, r.Unit, r.Month, r.Hours)
hours_actual_units = set(H.loc[(H['Months Actual'] > 0) | (H['NovBasis'].astype(str).str.startswith('Actual')), 'Unit'])

# active months
def months_active(a):
    uid = a['id']
    if a['roster']:
        od = pd.to_datetime(a['orig'])
        start = 1 if od.year < 2026 else od.month
        return set(range(start, NM + 1))
    act = set()
    for gg in (maint, fcard, mil, hrs):
        if uid in gg: act |= {m for m in M if gg[uid][m - 1] != 0}
    be = book_end(uid) if isinstance(uid, int) else None
    if be: act |= {1, be} if act else set(range(1, be + 1))   # on the books -> in service from Jan through its last book month
    return set(range(min(act), max(act) + 1)) if act else set()
for a in A.values():
    a['active'] = sorted(months_active(a))

# depreciation = actual book depreciation (Jan–Sep files; October carries September) for every unit on the books
book_cat = D[D.Unit.notna()].groupby('Unit')['Spend Category'].first()
def book_months(u):
    """months a unit is charged book depreciation: first book month .. last (October if still on the latest file)"""
    bm = BOOKM.get(u)
    if not bm: return set()
    mon = [b for b in bm if b <= 9]
    out = set()
    if mon:   # monthly files: first month .. last month on the books (gaps carried), no bridging to October
        last = max(mon); end = last if last == 9 else min(b for b in BMS if b > last) - 1
        out = set(range(min(mon), min(end, 9) + 1))
    if 10 in bm: out |= set(range(10, NM + 1))   # November carries October until the November listing
    return out
for uid, a in A.items():
    act = a['active']
    if not act: continue
    bmonths = book_months(uid) if isinstance(uid, int) else set()
    for m in sorted(set(act) & bmonths):
        if m > 10:   # months after the latest listing: the unit's regular monthly amount (Sep if on the books Sep and Oct, so October catch-ups/true-ups don't repeat)
            bmu = BOOKM[uid]; amt_m = bmu[9] if (9 in bmu and 10 in bmu) else bmu.get(10, book_amt(uid, m))
            add(dep, uid, m, amt_m)
        else:
            add(dep, uid, m, BOOKM[uid].get(m, book_amt(uid, m)))
    if uid in OCT_ADJ and 10 in act: add(dep, uid, 10, OCT_ADJ[uid])   # October book true-up
    if a['roster']:
        a['fully_dep'] = bool(a['owned'] and uid not in BOOKM or (uid in BOOKM and LAST_BM not in BOOKM[uid] and a['owned']))
        a['on_books'] = uid in BOOKM
    elif isinstance(uid, int) and uid in BOOKM:
        life = 84 if 'Forklift' in str(book_cat[uid]) else 60
        a['cost'] = round(BOOKM[uid][min(BOOKM[uid])] * life, 2); a['costsrc'] = 'Implied from 2026 book depreciation'
    if a['cost']:
        for m in act:
            add(tax, uid, m, a['cost'] * TAX_RATE)
            if a['cls'] in REG_CLASSES: add(reg, uid, m, a['cost'] * REG_RATE)

# rolling tarp systems: match to their trailer (explicit trailer # in the description, else tarp # - 14000), add book depreciation + taxes
tarp_rows = []
TD = D[TARP & D.Unit.notna() & (D.BM == D.groupby('Unit').BM.transform('max'))].copy()   # latest record set per tarp
TD['desc'] = TD['Asset ID'].astype(str).str.extract(r'\((.*)\)')[0].fillna('')
for u, g in TD.groupby('Unit'):
    u = int(u); tamt = float(g['Depreciation Amount'].sum()); desc = '; '.join(sorted(set(g.desc)))
    m = re.search(r'\b(53\d{4})\b', desc)
    cand = A.get(u - 14000)
    tgt = int(m.group(1)) if m and int(m.group(1)) in A else (u - 14000 if cand and cand['cls'] == 'Trailer' and 'Flatbed' in str(cand['type'])
                                                                and cand['store'] == g['store'].iloc[0] else None)
    if tgt:
        a = A[tgt]; a.setdefault('tarps', []).append(str(u)); te = book_end(u); te = NM if te == LAST_BM else te
        for mth in a['active']:
            if mth <= te:
                ba = book_amt(u, mth); add(dep, tgt, mth, ba); add(tax, tgt, mth, BOOKM[u][min(BOOKM[u])] * 60 * TAX_RATE)
        tarp_rows.append((u, tgt, a['store'], tamt, desc))
    else:
        st = g['store'].iloc[0]; ensure_store(st)
        te = book_end(u); te = NM if te == LAST_BM else te
        A[u] = dict(id=u, store=st, cls='Trailer', type='Rolling tarp / trailer equipment', make='', owned=True, cost=round(BOOKM[u][min(BOOKM[u])] * 60, 2),
                    costsrc='Implied from 2026 book depreciation', orig='', status='In service (book only)', roster=False, active=list(range(1, te + 1)))
        for mth in range(1, te + 1):
            add(dep, u, mth, book_amt(u, mth)); add(tax, u, mth, BOOKM[u][min(BOOKM[u])] * 60 * TAX_RATE)
        tarp_rows.append((u, None, st, tamt, desc))

# onsite diesel -> trucks/LD at the site by that month's miles
OS = pd.read_excel(U + 'a387c44d-Onsite_Fuel_Cost_353_356_359_Jan_Oct2026.xlsx', sheet_name='Monthly Cost', header=3).iloc[:10]
# November: weekly Fuel_Summary by site (Burnet = 359, Dayton = 353, Midland = 356)
_on = pd.read_excel(U + '3507e57f-November_2026_Onsite_Fuel_by_Location.xlsx', sheet_name='November by Location', header=3)
_on = _on[_on['Location'].notna() & _on['Total Cost'].notna()].set_index('Location')
_site = {'359': 'Burnet (Mc Reload)', '353': 'Dayton', '356': 'Midland'}
OS = pd.concat([OS, pd.DataFrame([{**{'Month': 'Nov'}, **{f'{k} Gal': float(_on.loc[v, 'Gallons']) for k, v in _site.items()},
                                   **{f'{k} Cost': float(_on.loc[v, 'Total Cost']) for k, v in _site.items()}}])], ignore_index=True)
onsite_src = {}
for i, row in OS.iterrows():
    m = i + 1
    for site in ['353', '356', '359']:
        cost = float(row[f'{site} Cost']); onsite_src[(site, m)] = cost
        ids = [u for u, a in A.items() if a['store'] == site and a['cls'] in ('Truck', 'LD Vehicle') and u in mil and mil[u][m - 1] > 0]
        tot = sum(mil[u][m - 1] for u in ids)
        if tot > 0:
            for u in ids: add(onsite, u, m, cost * mil[u][m - 1] / tot)
        else:
            add_loc(site, 'onsite', m, cost)

# propane -> forklifts at location by hours (bottle fix x5 for 032/061/007; skip 122)
# 359 Burnet and 489 EWP Program share the 359 propane account: the 359 line is split by forklift count; the separate 489 forecast line is dropped (double count)
BOTTLE = {'32', '61', '7'}
SHARED = ('359', '489')
_fk = R_OCT[R_OCT['Asset Class'] == 'Forklift'].assign(store=R_OCT['Store Number'].map(sc)).groupby('store').size()   # Jan–Oct split: 10/31 roster
FK_SPLIT = {s: float(_fk.get(s, 0)) / float(sum(_fk.get(x, 0) for x in SHARED)) for s in SHARED}
prop_src = {}
prop_cost = {}
for r in prop_raw.itertuples(index=False):
    s = sc(r.Location)
    if s == '122' or s == '489': continue
    for m, mn in zip(M[:10], MN[:10]):   # forecast months Jan–Oct
        c = float(getattr(r, mn)) * (5 if s in BOTTLE else 1)
        prop_src[(s, m)] = c
        if s == '359':
            for x in SHARED: prop_cost[(x, m)] = c * FK_SPLIT[x]
        else:
            prop_cost[(s, m)] = c
# November propane actuals: AmeriGas + Pinnacle by store; Abilene and the small-provider stores estimated (forecast gallons x Nov blended actual $/gal)
_ag = pd.read_excel(U + '835d7c33-AmeriGas_806624917_by_store_5.xlsx', header=2); _ag = _ag[_ag['Store Number'].notna()]
_pn = pd.read_excel(U + '6651a64c-Pinnacle_November2026_Breakdown.xlsx', sheet_name='Store Location Summary', header=6).iloc[:, :7]; _pn.columns = [str(c).strip() for c in _pn.columns]; _pn = _pn[_pn['Store Number'].notna()]
NOV_PROP = {}
for st, c in zip(_ag['Store Number'], _ag['Total Amount']): NOV_PROP[sc(st)] = NOV_PROP.get(sc(st), 0) + float(c)
for st, c in zip(_pn['Store Number'], _pn['Total Invoiced']): NOV_PROP[sc(st)] = NOV_PROP.get(sc(st), 0) + float(c)
NOV_GAL = float(_ag['Total Gallons'].sum() + _pn['Total Gallons'].sum()); NOV_PPG = sum(NOV_PROP.values()) / NOV_GAL
_pg = pd.read_excel(U + 'cb200497-Propane_2027_by_Location_Month.xlsx', sheet_name='Gallons'); _pg = _pg[_pg.Location.notna()]
NOV_EST = {}
for st, g in zip(_pg.Location, _pg.Oct):
    s_ = sc(st)
    if s_ in ('122', '489') or s_ in NOV_PROP: continue
    NOV_EST[s_] = float(g) * (5 if s_ in BOTTLE else 1) * NOV_PPG
_fkN = R[R['Asset Class'] == 'Forklift'].groupby('store').size()
FK_SPLIT_NOV = {s: float(_fkN.get(s, 0)) / float(sum(_fkN.get(x, 0) for x in SHARED)) for s in SHARED}
if NM >= 11:
    for s_, c in list(NOV_PROP.items()) + list(NOV_EST.items()):
        prop_src[(s_, 11)] = c
        if s_ == '359':
            for x in SHARED: prop_cost[(x, 11)] = c * FK_SPLIT_NOV[x]
        else:
            prop_cost[(s_, 11)] = c
prop_489_dropped = float(sum(float(getattr(r, mn)) for r in prop_raw.itertuples(index=False) if sc(r.Location) == '489' for mn in MN[:10]))
for (s, m), c in prop_cost.items():
        fl = [u for u, a in A.items() if a['store'] == s and a['cls'] == 'Forklift' and m in a['active']]
        tot = sum(hrs[u][m - 1] for u in fl if u in hrs)
        if tot > 0:
            for u in fl:
                if u in hrs and hrs[u][m - 1] > 0: add(propane, u, m, c * hrs[u][m - 1] / tot)
        elif fl:
            for u in fl: add(propane, u, m, c / len(fl))
        else:
            add_loc(s, 'propane', m, c)

# pickup / cargo van standard maintenance rate (replaces recorded maintenance)
PICKUP_RATE = 0.14
maint_rec = {}
std_units = []
for uid, a in A.items():
    if a['cls'] == 'LD Vehicle' and str(a['type']).strip() in ('Pickup', 'Cargo Van', ''):
        a['pickup'] = str(a['type']).strip() != 'Cargo Van'
        a['std'] = True
        maint_rec[uid] = maint.get(uid, np.zeros(NM)).copy()
        maint[uid] = mil.get(uid, np.zeros(NM)) * PICKUP_RATE
        std_units.append(uid)
pk_rec = float(sum(v.sum() for v in maint_rec.values())); pk_std = float(sum(maint[u].sum() for u in std_units))

# ---------------------------------------------------------------- output
COMPS = ['maint', 'fuel_card', 'onsite', 'propane', 'dep', 'reg', 'tax']
G = dict(maint=maint, fuel_card=fcard, onsite=onsite, propane=propane, dep=dep, reg=reg, tax=tax)
def r2(x): return [round(float(v), 2) for v in x]
assets_out = []
for uid, a in A.items():
    rows = {c: G[c].get(uid, np.zeros(NM)) for c in COMPS}
    mi = mil.get(uid, np.zeros(NM)); hr = hrs.get(uid, np.zeros(NM))
    if not a['active'] and not any(v.any() for v in rows.values()) and not mi.any():
        continue
    assets_out.append(dict(
        id=str(uid).replace('RENT:', ''), s=a['store'], c=a['cls'], t=a['type'], mk=a['make'], own=a['owned'], cost=a['cost'], cs=a['costsrc'],
        o=a['orig'], st=a['status'], r=a['roster'], fd=a.get('fully_dep', False),
        act=[1 if m in a['active'] else 0 for m in M],
        **{c: r2(rows[c]) for c in COMPS}, mi=r2(mi), hr=[round(float(v), 1) for v in hr],
        me=sorted(mil_est.get(uid, [])), pk=1 if a.get('pickup') else 0, std=1 if a.get('std') else 0,
        mrec=r2(maint_rec[uid]) if uid in maint_rec else None, tarps=a.get('tarps'), won=WO_N.get(uid) if isinstance(uid, int) else None, wod=WO_D.get(uid) if isinstance(uid, int) else None, he=(0 if uid in hours_actual_units else (1 if uid in hrs else 0))))
loc_out = [dict(s=s, comp=c, v=r2(v)) for (s, c), v in loc_level.items()]
# locations excluded from the analysis (Store Development, Fleet pool, Corporate, Rio Truss) — per Fleet 12/16/26
EXCL_LOC = {'730', '735', '900', '950'}
excl = {c: sum(sum(a[c]) for a in assets_out if a['s'] in EXCL_LOC) for c in COMPS}
excl['loc'] = sum(sum(r['v']) for r in loc_out if r['s'] in EXCL_LOC)
excl['miles'] = sum(sum(a['mi']) for a in assets_out if a['s'] in EXCL_LOC); excl['n'] = sum(1 for a in assets_out if a['s'] in EXCL_LOC)
assets_out = [a for a in assets_out if a['s'] not in EXCL_LOC]
loc_out = [r for r in loc_out if r['s'] not in EXCL_LOC]

# ---------------------------------------------------------------- notes / data issues
def fmt(v): return f'${v:,.0f}'
nr = [a for a in A.values() if not a['roster'] and not str(a['id']).startswith('RENT:')]
issues = []
issues.append(dict(cat='Assets', item='Units not on the '+ROSTER_DATE+' roster (disposed during 2026)', n=len(nr),
    detail='History kept in the months they had fuel, miles, spend or hours. Depreciation uses the 2026 monthly book amounts (Jan–Sep monthly files; October from the Oct-close asset listing YTD less Jan–Sep) and stops when a unit drops off the books; original cost for reg/tax implied from book depreciation × life.',
    list=', '.join(str(a['id']) for a in sorted(nr, key=lambda x: str(x['id']))[:400])))
nocost = [a for a in nr if not a['cost']]
issues.append(dict(cat='Assets', item='Disposed units with no book record (no depreciation / reg / tax)', n=len(nocost), detail='Only actual spend and fuel are carried.', list=', '.join(str(a['id']) for a in nocost)))
rnocost = R[(R['Asset Original Value'].isna()) | (R['Asset Original Value'] <= 0)]
tm = [r for r in tarp_rows if r[1]]; tu = [r for r in tarp_rows if not r[1]]
issues.append(dict(cat='Assets', item='Rolling tarp systems matched to trailers', n=len(tm),
    detail=f'Capitalized separately on the books (545xxx–548xxx). Matched by the trailer # in the asset description, else tarp # − 14000 when that is a flatbed trailer at the same location. Their book depreciation ({fmt(sum(r[3] for r in tm))}/mo) and taxes are added to the trailer for all active months; no registration.',
    list=', '.join(f'{r[0]}→{r[1]}' for r in tm)))
issues.append(dict(cat='Assets', item='Tarp / trailer equipment with no matching trailer', n=len(tu),
    detail=f'Kept as their own Trailer-class rows at their cost center for Jan–Oct: {fmt(sum(r[3] for r in tu))}/mo depreciation plus taxes, no registration. Confirm which trailers these belong to.',
    list='; '.join(f'{r[0]} ({r[2]}): {r[4][:60]}' for r in tu)))
issues.append(dict(cat='Assets', item='Roster units with no original value', n=len(rnocost), detail='Depreciation comes from the books if present; no registration or taxes calculated.', list=', '.join(map(str, rnocost['Asset Name']))))
issues.append(dict(cat='Assets', item='Owned roster units fully depreciated / off the books by September', n=sum(1 for a in A.values() if a.get('fully_dep')), detail='Depreciation follows the books, so it stops the month a unit drops off; registration and taxes still charged on original cost.', list=''))
issues.append(dict(cat='Assets', item='Leased units', n=int((R['Asset Ownership'] != 'Company Owned').sum()), detail='Depreciation only if on the books (none expected). Taxes/registration applied only where an original value exists.', list=''))
if len(filled_df):
    issues.append(dict(cat='Miles', item='Missing telematics months filled with neighbor-month average', n=len(filled_df),
        detail='A vehicle reported in the months before and after but not in a month gets the neighbor average. Estimated miles: ' +
        ', '.join(f"{MN[m-1]} {int(v):,}" for m, v in filled_df.groupby('Month').Miles.sum().items()), list=''))
else:
    issues.append(dict(cat='Miles', item='Telematics miles: all months actual', n=NM,
        detail='All ten months use the Geotab Utilization report re-pulled 11/17/26 (Jan–Sep) plus the original October Utilization report. No miles are estimated.', list=''))
issues.append(dict(cat='Miles', item='Sub / rental units with no unit number', n=int(rent.groupby(Mi['aid']).any().sum()),
    detail='Kept as their own rows at their store (mostly 359). They share onsite diesel by miles.', list=', '.join(sorted(Mi.loc[rent, 'Vehicle'].unique()))))
issues.append(dict(cat='Hours', item='Forklift / TMFL hours Jan–Aug are estimates', n=int(H.Unit.nunique()),
    detail='Estimated from each unit\'s lifetime average hrs/month; DVIR actuals start 8/24. Units with no actual readings: ' + str(sum(1 for a in assets_out if a['he'] == 1)), list=''))
chk = H[H.Month <= 10].drop_duplicates('Unit'); chk = chk[chk['Check'].notna()]
issues.append(dict(cat='Hours', item='Hours flagged by the Check column (possible meter entry errors)', n=len(chk), detail='Used as provided — review these units before relying on their cost per hour.',
    list='; '.join(f"{u}: {c}" for u, c in zip(chk.Unit, chk.Check))))
nohrs = R[R['Asset Class'].isin(['Forklift', 'TMFL']) & ~R['Asset Name'].isin(H.Unit)]
issues.append(dict(cat='Hours', item='Roster forklifts/TMFLs with no hours', n=len(nohrs), detail='Costs included; no cost per hour.', list=', '.join(map(str, nohrs['Asset Name']))))
issues.append(dict(cat='Assets', item='Locations excluded: 730 Store Development, 735 Fleet, 900 Corporate, 950 Rio Truss', n=excl['n'],
    detail=f'Not part of the analysis per Fleet. Excluded costs Jan–Oct: {fmt(sum(excl[c] for c in COMPS) + excl["loc"])} (maintenance {fmt(excl["maint"])}, fuel {fmt(excl["fuel_card"])}, depreciation {fmt(excl["dep"])}) and {excl["miles"]:,.0f} miles.', list=''))
issues.append(dict(cat='Spend', item='Pickups & cargo vans: standard maintenance rate $0.14/mile', n=len(std_units),
    detail=f'Fexa captures little pickup spend (over half of pickups show none). Recorded maintenance of {fmt(pk_rec)} replaced by $0.14 × miles = {fmt(pk_std)} (160K-mile life, 3/4-ton gas, job-site use with occasional towing). Recorded spend still shown per unit on the Assets tab.', list=''))
issues.append(dict(cat='Spend', item='Multi-asset invoices split evenly across assets', n=int((SP.n_assets > 1).sum()),
    detail=f'Same invoice/work order total repeated on each asset; split removes {fmt(split_extra)} of double counting.', list=''))
issues.append(dict(cat='Spend', item='Non-fleet equipment spend excluded from cost per mile', n=len(nonfleet),
    detail=f'{fmt(nonfleet.amt.sum())} — insulation blowers, Holtec saw, ancillary materials, non-numeric asset IDs. Shown in totals as "Non-fleet".', list=', '.join(sorted(nonfleet['Asset Name'].astype(str).unique()))))
issues.append(dict(cat='Spend', item='Registration / tax invoices removed from maintenance', n=len(regtax_ex),
    detail=f'{fmt(regtax_ex.amt.sum())} removed to avoid double counting with calculated registration & taxes.', list=''))
issues.append(dict(cat='Fuel', item='Generic fuel cards (no unit number)', n=int(F.Unit.isna().sum()), detail=f'{fmt(F.loc[F.Unit.isna(), "Net Cost"].sum())} charged to the billed store, not to an asset.', list=''))
issues.append(dict(cat='Fuel', item='Onsite diesel Jan–Sep price is estimated', n=3, detail='Gallons exact from tank export; Jan–Sep $/gal implied, Oct from Sun Coast quotes; Nov from the weekly Fuel_Summary workbooks (Suncoast delivered pricing). Allocated to trucks at 353/356/359 by monthly miles.', list=''))
issues.append(dict(cat='Fuel', item='Propane: 359 Burnet and 489 EWP Program share the 359 account', n=2,
    detail=f'The 359 propane is split by forklift count ({FK_SPLIT["359"]*100:.0f}% / {FK_SPLIT["489"]*100:.0f}%); the separate 489 forecast line ({fmt(prop_489_dropped)} Jan–Oct) was a double count and is removed.', list=''))
issues.append(dict(cat='Fuel', item='Propane November: AmeriGas and Pinnacle actuals; some locations estimated', n=len(NOV_PROP) + len(NOV_EST),
    detail=f'{len(NOV_PROP)} locations from November invoices ({fmt(sum(NOV_PROP.values()))}, {NOV_GAL:,.0f} gal, ${NOV_PPG:.2f}/gal blended). Estimated at forecast gallons × ${NOV_PPG:.2f}: ' + ', '.join(f'{k} {fmt(v)}' for k, v in sorted(NOV_EST.items())) + '. Actual prices run well above the forecast plan rate (~$1.54/gal) used for Jan–Oct.', list=''))
issues.append(dict(cat='Spend', item='November maintenance likely understated (late invoices)', n=int((SP.Month == NM).sum()),
    detail='The 11/30 spend export has November invoices received so far. September and October each grew $80K–$170K after month-end, so expect November to rise when re-exported.', list=''))
issues.append(dict(cat='Fuel', item='Propane from 2027 forecast file used as 2026', n=int(len(prop_raw) - 1), detail='Gallons per location/month × plan rate; allocated to forklifts by hours. Palestine, Mt. Pleasant, Brownwood converted from bottle counts (×5 gal). Canyon Lake (122) excluded.', list=''))

# location assignment differences for roster units (informational)
recon = dict(
    maint_src=float(SP[amt].sum()), maint_split_removed=float(split_extra), maint_nonfleet=float(nonfleet.amt.sum()), maint_regtax=float(regtax_ex.amt.sum()),
    maint_assets=float(sum(v.sum() for v in maint.values())), pickup_recorded=pk_rec, pickup_std=pk_std,
    fuel_card_src=float(F['Net Cost'].sum()), fuel_card_out=float(sum(v.sum() for v in fcard.values()) + gen.sum()),
    onsite_src=float(sum(onsite_src.values())), onsite_out=float(sum(v.sum() for v in onsite.values()) + sum(v.sum() for (s, c), v in loc_level.items() if c == 'onsite')),
    propane_src=float(sum(prop_src.values())), propane_out=float(sum(v.sum() for v in propane.values()) + sum(v.sum() for (s, c), v in loc_level.items() if c == 'propane')),
    miles_src=float(Mi.Distance.sum()), miles_filled=float(filled_df.Miles.sum()), miles_out=float(sum(v.sum() for v in mil.values())),
    hours_src=float(H.Hours.sum()), hours_out=float(sum(v.sum() for v in hrs.values())),
    excl_total=float(sum(excl[c] for c in COMPS) + excl['loc']), excl_miles=float(excl['miles']), excl_maint=float(excl['maint']), excl_fuel=float(excl['fuel_card']), excl_dep=float(excl['dep']),
    dep_out=float(sum(v.sum() for v in dep.values())), book_jan_sep=float(sum(v for u in BOOKM for b, v in BOOKM[u].items() if b <= 9)), book_ytd_oct=float(_ytd.sum()), dep_jan_sep=float(sum(v[:9].sum() for v in dep.values())), reg_out=float(sum(v.sum() for v in reg.values())), tax_out=float(sum(v.sum() for v in tax.values())),
)
nf = nonfleet.groupby(['store', 'Month']).amt.sum()
nonfleet_out = {}
for (s, m), v in nf.items():
    if s in EXCL_LOC: continue
    ensure_store(s); nonfleet_out.setdefault(s, [0] * NM)[m - 1] = round(float(v), 2)

# district rules: the Pharr multi-department group (033 Pharr, 355 Pharr Reload, 355CD Pharr Central Delivery) always reports in Region 05
DISTRICT_RULES = {'33': 'Region 05', '355': 'Region 05', '355CD': 'Region 05'}
for k, v in stores.items():
    if k in DISTRICT_RULES: v['district'] = DISTRICT_RULES[k]
    elif 'multi-department' in str(v['district']).lower(): v['district'] = 'Region 05'
used = {a['s'] for a in assets_out} | {r['s'] for r in loc_out} | set(nonfleet_out)
stores = {k: v for k, v in stores.items() if k in used}
out = dict(months=MN, stores=stores, assets=assets_out, loc=loc_out, nonfleet=nonfleet_out, issues=issues, recon=recon,
           built=pd.Timestamp.today().strftime('%Y-%m-%d'), through={10:'Oct 31, 2026',11:'Nov 30, 2026',12:'Dec 31, 2026'}[NM], roster_date=ROSTER_DATE+'/26', rates=dict(tax=TAX_RATE, reg=REG_RATE))
json.dump(out, open('data.json', 'w'), separators=(',', ':'), default=lambda o: None if (isinstance(o, float) and np.isnan(o)) else str(o))
print(json.dumps(recon, indent=1))
print('assets', len(assets_out), 'loc rows', len(loc_out), 'stores', len(stores))
