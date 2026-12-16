import pandas as pd, re
U='/mnt/user-data/uploads/'
# current roster: 11/30/26 Daily Fleet Asset Report (no Asset Class column -> map from template via the 10/31 roster)
R_OCT=pd.read_excel(U+'c06aef92-Current_Assets_10_31_2026.xlsx'); R_OCT['Asset Class']=R_OCT['Asset Class'].str.strip()
_tm=R_OCT.drop_duplicates('Asset Template Name').set_index('Asset Template Name')['Asset Class'].to_dict()
_mp=pd.read_excel(U+'c06aef92-Current_Assets_10_31_2026.xlsx',sheet_name=1,header=3)
for a_,b_ in zip(_mp.iloc[:,0],_mp.iloc[:,1]):
    if isinstance(a_,str): _tm.setdefault(a_.strip(), str(b_).strip())
R=pd.read_excel(U+'c509720a-Daily_Fleet_Asset_Report_11_30_2026.xlsx')
R['Asset Class']=R['Asset Template Name'].map(lambda t: _tm.get(t, _tm.get(str(t).strip())))
R=R[~R['Store Number'].astype(str).isin(['730','735','900','950'])].copy()   # locations excluded from the analysis
R['Asset Ownership']=R['Asset Ownership'].fillna('Company Owned')
ROSTER_DATE='11/30'
FUEL={1:'2fb350ae-Company_Fuel_Jan_2026',2:'dd920b6c-Company_Fuel_Feb',3:'1ecffa0b-March_Company_Fuel',
      4:'5a70c13f-April_Fuel_Transactions',5:'7780d629-May_2026_Fuel_Card_Transaciotns_WEX',6:'b1007def-Fuel_Transactions_June_2026',
      7:'5a784177-Wex_Download_July',8:'69bfb840-August_Fuel',9:'02c1ce52-September_Fuel_2026',10:'0e885de4-October_Fuel_2026',
      11:'3594cad2-November_Fuel_W30'}
MILES={1:'726b0cf9-Janaury_Miles_REV_11_17',2:'d53eb4a5-February_Miles_REV_11_17',3:'282ceef9-Miles_Driven_March_REV_11_17_V2',
       4:'6b1df528-APril_Miles_REV_11_17',5:'102ea518-May_Miles_2026_REV_11_17',6:'e164d94d-June_Miles_REV_11_17',
       7:'7f9fdf9b-July_MIles_REV_11_17',8:'b39fccef-August_Miles_REV_11_17',9:'35a1e926-September_Miles_REV_11_17',10:'6642bda1-October_Miles',
       11:'9ed13d2f-November_Miles'}
def _fuel_sheet(p):
    x=pd.ExcelFile(U+p+'.xlsx')
    for s in x.sheet_names:
        d=x.parse(s)
        if 'Transaction Date' in d.columns: return d
    raise ValueError(p)
def fuel():
    out=[]
    for m,p in FUEL.items():
        f=_fuel_sheet(p); f['Month']=m; out.append(f)
    f=pd.concat(out,ignore_index=True)
    f['Unit']=pd.to_numeric(f['Custom Vehicle/Asset ID'],errors='coerce')
    return f
def miles():
    out=[]
    for m,p in MILES.items():
        d=pd.read_excel(U+p+'.xlsx',sheet_name='Report'); d.columns=[c.strip() for c in d.columns]
        d=d.rename(columns={'Asset':'Vehicle','Distance driven':'Distance'})
        v=d['Vehicle'].astype(str)
        d['Sold']=v.str.contains('sold',case=False)
        d['Store']=v.str.replace(r'^(?i:sold)-','',regex=True).str.split('-').str[0].str.lstrip('0')
        d=d[['Store','Vehicle','Distance','Sold']].copy(); d['Month']=m; d['src']=p; out.append(d)
    d=pd.concat(out,ignore_index=True)
    d['Unit']=pd.to_numeric(d['Vehicle'].astype(str).str.extract(r'(?:^|-)(\d{5,6})(?:-|$)')[0],errors='coerce')
    return d
HOURS='44f51cc8-mccoys_monthly_hours_2026'
MON=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct']
def hours():
    out=[]
    for s,fleet in [('Store Forklifts','Store Forklift'),('Distribution Forklifts','Distribution Forklift'),('TMFLs','TMFL')]:
        d=pd.read_excel(U+HOURS+'.xlsx',sheet_name=s,header=3)
        d=d[pd.to_numeric(d['Asset #'],errors='coerce').notna()].copy()
        d['Unit']=d['Asset #'].astype(int); d['Fleet']=fleet
        l=d.melt(id_vars=['Unit','Fleet','Location','Months Actual','Check'],value_vars=MON,var_name='Mon',value_name='Hours')
        l['Month']=l.Mon.map({m:i+1 for i,m in enumerate(MON)})
        l['Hours']=pd.to_numeric(l.Hours,errors='coerce').fillna(0)
        out.append(l.drop(columns='Mon'))
    # November: separate workbook (meter 10/31 -> 11/30)
    for s,fleet in [('Store Forklifts','Store Forklift'),('Distribution Forklifts','Distribution Forklift'),('TMFLs','TMFL')]:
        d=pd.read_excel(U+HOURS_NOV+'.xlsx',sheet_name=s,header=3)
        d=d[pd.to_numeric(d['Asset #'],errors='coerce').notna()].copy()
        out.append(pd.DataFrame(dict(Unit=d['Asset #'].astype(int),Fleet=fleet,Location=d['Location'],Hours=pd.to_numeric(d['Nov 2026 Hours'],errors='coerce').fillna(0),
                                     Month=11,NovBasis=d['Basis'])))
    return pd.concat(out,ignore_index=True)
HOURS_NOV='aa8f79e5-mccoys_forklift_tmfl_hours_nov_2026'
