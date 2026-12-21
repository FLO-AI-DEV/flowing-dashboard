"""The six read-only queries one inventory snapshot is made of (Easy Trade, FW2ETrade14, SQL Server 2016).

The tunnel returns at most 1,000 rows per query and counts every request, so each query packs its rows into ONE text
value: fields joined by "~", rows ended by a line break (FOR XML PATH, as SQL Server 2016 has no STRING_AGG).
Designs are split into DESIGN_PARTS queries by ID so no single answer gets too big (~600 KB each).

Stock ledger: TblStockDetails_2_2026_2027 (this financial year; OP = opening stock on 1 April). sd_Qty is signed:
in (OP, PU purchase, SR sales return, TI transfer in, PHI physical-count gain, ...) is positive, out (SL sale,
PR purchase return, TO, PHO, ...) negative, so a design's stock is the plain sum.
"""
from __future__ import annotations

LEDGER = "TblStockDetails_2_2026_2027"
DESIGN_PARTS = 4


def _txt(col: str) -> str:
    """A text column made safe for the packed format: no "~", and no control characters (line breaks would split a
    row, and FOR XML refuses characters such as CHAR(3), which some design names really contain)."""
    sql = f"REPLACE(ISNULL({col},''),'~','-')"
    for c in range(1, 32):
        sql = f"REPLACE({sql},CHAR({c}),' ')"
    return sql


def _day(col: str) -> str:
    return f"ISNULL(CONVERT(char(8),{col},112),'')"


# fields of one design row, in order (see parse_designs)
DESIGN_FIELDS = ["id", "stock", "op", "pu", "puv", "pr", "sl", "slv", "sr", "s30", "s90", "p30", "fpu", "lpu", "lsl",
                 "opin", "shops", "rate", "prod", "sup", "dept", "pattern", "code", "desc", "img", "s60"]   # s60 last: older cached copies lack it


def designs_sql(part: int, parts: int = DESIGN_PARTS) -> str:
    sl = "s.sd_VType='SL'"
    return f"""WITH a AS (SELECT s.sd_DesignID d,
 SUM(s.sd_Qty) st,
 SUM(CASE WHEN s.sd_VType='OP' THEN s.sd_Qty ELSE 0 END) op,
 SUM(CASE WHEN s.sd_VType='PU' THEN s.sd_Qty ELSE 0 END) pu,
 SUM(CASE WHEN s.sd_VType='PU' THEN s.sd_Amount ELSE 0 END) puv,
 SUM(CASE WHEN s.sd_VType='PR' THEN -s.sd_Qty ELSE 0 END) pr,
 SUM(CASE WHEN {sl} THEN -s.sd_Qty ELSE 0 END) sl,
 SUM(CASE WHEN {sl} THEN s.sd_Amount ELSE 0 END) slv,
 SUM(CASE WHEN s.sd_VType='SR' THEN s.sd_Qty ELSE 0 END) sr,
 SUM(CASE WHEN {sl} AND s.sd_VDate>=DATEADD(day,-30,GETDATE()) THEN -s.sd_Qty ELSE 0 END) s30,
 SUM(CASE WHEN {sl} AND s.sd_VDate>=DATEADD(day,-60,GETDATE()) THEN -s.sd_Qty ELSE 0 END) s60,
 SUM(CASE WHEN {sl} AND s.sd_VDate>=DATEADD(day,-90,GETDATE()) THEN -s.sd_Qty ELSE 0 END) s90,
 SUM(CASE WHEN s.sd_VType='PU' AND s.sd_VDate>=DATEADD(day,-30,GETDATE()) THEN s.sd_Qty ELSE 0 END) p30,
 MIN(CASE WHEN s.sd_VType='PU' THEN s.sd_VDate END) fpu,
 MAX(CASE WHEN s.sd_VType='PU' THEN s.sd_VDate END) lpu,
 MAX(CASE WHEN {sl} THEN s.sd_VDate END) lsl,
 MIN(CASE WHEN s.sd_VType='OP' THEN s.sd_LastStockLastInDate END) opin,
 COUNT(DISTINCT CASE WHEN {sl} THEN s.sd_LedgerID END) shops,
 MAX(CASE WHEN s.sd_VType IN ('PU','OP') THEN s.sd_Rate END) rate,
 MAX(s.sd_ProductID) prod
 FROM {LEDGER} s WHERE s.sd_DesignID % {parts} = {part} GROUP BY s.sd_DesignID)
SELECT (SELECT CONCAT(a.d,'~',a.st,'~',a.op,'~',a.pu,'~',CAST(a.puv AS bigint),'~',a.pr,'~',a.sl,'~',CAST(a.slv AS bigint),'~',
 a.sr,'~',a.s30,'~',a.s90,'~',a.p30,'~',{_day('a.fpu')},'~',{_day('a.lpu')},'~',{_day('a.lsl')},'~',{_day('a.opin')},'~',
 a.shops,'~',ISNULL(a.rate,0),'~',ISNULL(a.prod,0),'~',ISNULL(m.Desg_LedgerId,0),'~',ISNULL(m.Desg_DeptId,0),'~',
 ISNULL(m.Desg_PatternId,0),'~',{_txt('m.Desg_Code')},'~',{_txt('m.Desg_Desc')},'~',{_txt('m.Desg_ImgPath')},'~',a.s60,CHAR(10))
 FROM a JOIN TabDesignMast m ON m.ID=a.d WHERE a.st<>0 OR a.sl<>0 OR a.pu<>0
 FOR XML PATH(''), TYPE).value('.','nvarchar(max)') AS blob"""


MONTH_FIELDS = ["ym", "sup", "prod", "dept", "sl", "slv", "sr", "pu", "puv"]

MONTHS_SQL = f"""WITH x AS (SELECT CONVERT(char(6),s.sd_VDate,112) ym, ISNULL(m.Desg_LedgerId,0) sup, ISNULL(s.sd_ProductID,0) prod,
 ISNULL(m.Desg_DeptId,0) dept,
 SUM(CASE WHEN s.sd_VType='SL' THEN -s.sd_Qty ELSE 0 END) sl, SUM(CASE WHEN s.sd_VType='SL' THEN s.sd_Amount ELSE 0 END) slv,
 SUM(CASE WHEN s.sd_VType='SR' THEN s.sd_Qty ELSE 0 END) sr,
 SUM(CASE WHEN s.sd_VType='PU' THEN s.sd_Qty ELSE 0 END) pu, SUM(CASE WHEN s.sd_VType='PU' THEN s.sd_Amount ELSE 0 END) puv
 FROM {LEDGER} s JOIN TabDesignMast m ON m.ID=s.sd_DesignID WHERE s.sd_VType IN ('SL','SR','PU')
 GROUP BY CONVERT(char(6),s.sd_VDate,112), m.Desg_LedgerId, s.sd_ProductID, m.Desg_DeptId)
SELECT (SELECT CONCAT(ym,'~',sup,'~',prod,'~',dept,'~',sl,'~',CAST(slv AS bigint),'~',sr,'~',pu,'~',CAST(puv AS bigint),CHAR(10))
 FROM x FOR XML PATH(''), TYPE).value('.','nvarchar(max)') AS blob"""

# Names: P product, L supplier (only those whose designs moved this year), D department, T cut / pattern,
# G godown; S = stock by godown and product. One row each: kind ~ id ~ name ~ extra
MASTERS_SQL = f"""WITH used AS (SELECT DISTINCT sd_ProductID p FROM {LEDGER}),
 sups AS (SELECT DISTINCT m.Desg_LedgerId l FROM TabDesignMast m WHERE m.ID IN (SELECT DISTINCT sd_DesignID FROM {LEDGER})),
 loc AS (SELECT sd_LocationID l, sd_ProductID p, SUM(sd_Qty) q FROM {LEDGER} GROUP BY sd_LocationID, sd_ProductID HAVING SUM(sd_Qty)<>0),
 r AS (
  SELECT 'P' k, p.pdtid i, {_txt('p.pdt_name')} n, '' x FROM MstProduct p WHERE p.pdtid IN (SELECT p FROM used)
  UNION ALL SELECT 'L', l.led_id, {_txt('l.led_name')}, {_txt('l.led_city')} FROM MstLedger l WHERE l.led_id IN (SELECT l FROM sups)
  UNION ALL SELECT 'D', d.DeptId, {_txt('d.DeptName')}, '' FROM MstDepartment d
  UNION ALL SELECT 'T', t.PatternId, {_txt('t.PatternName')}, '' FROM MstPattern t
  UNION ALL SELECT 'G', g.loc_id, {_txt('g.loc_desc')}, '' FROM TabLocationMaster g
  UNION ALL SELECT 'S', loc.l, CAST(loc.p AS nvarchar(20)), CAST(loc.q AS nvarchar(30)) FROM loc)
SELECT (SELECT CONCAT(k,'~',i,'~',n,'~',x,CHAR(10)) FROM r FOR XML PATH(''), TYPE).value('.','nvarchar(max)') AS blob"""


def shops_sql(supplier_ids: list[int]) -> str:
    """Top shops buying the chosen vendors' designs (all designs when no vendor is chosen). Asked only when a report
    is downloaded, and cached."""
    extra = f" AND m.Desg_LedgerId IN ({','.join(str(int(s)) for s in supplier_ids)})" if supplier_ids else ""
    return f"""SELECT TOP 15 {_txt('l.led_name')} shop, SUM(CASE WHEN s.sd_VType='SL' THEN -s.sd_Qty ELSE 0 END) pcs,
 CAST(SUM(CASE WHEN s.sd_VType='SL' THEN s.sd_Amount ELSE 0 END) AS bigint) value,
 COUNT(DISTINCT CASE WHEN s.sd_VType='SL' THEN s.sd_DesignID END) designs,
 CONVERT(char(8),MAX(CASE WHEN s.sd_VType='SL' THEN s.sd_VDate END),112) last_bought,
 SUM(CASE WHEN s.sd_VType='SR' THEN s.sd_Qty ELSE 0 END) returned
 FROM {LEDGER} s JOIN TabDesignMast m ON m.ID=s.sd_DesignID JOIN MstLedger l ON l.led_id=s.sd_LedgerID
 WHERE s.sd_VType IN ('SL','SR'){extra}
 GROUP BY l.led_name HAVING SUM(CASE WHEN s.sd_VType='SL' THEN -s.sd_Qty ELSE 0 END)>0 ORDER BY pcs DESC"""


# City names (the ledger keeps only a city id). Asked on its own, at most once a day, and never needed: if it fails the
# stock read still goes through and the city comes from the vendor's name, e.g. "YUFTA LLP (JAIPUR)".
CITIES_SQL = f"""SELECT (SELECT CONCAT(c.cityid,'~',{_txt('c.cityname')},CHAR(10)) FROM Mstcity c
 FOR XML PATH(''), TYPE).value('.','nvarchar(max)') AS blob"""
