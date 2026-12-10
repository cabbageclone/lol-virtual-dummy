/* Evaluates ability damage formulas taken from the game files (CommunityDragon). */
const ABX={};
ABX.stat=(ctx,s,f)=>{const S=ctx.S,k=s||0,fm=f||0;
  const tb=(tot,base)=>fm===1?base:fm===2?tot-base:tot;
  switch(k){case 0:return S.ap;case 1:return tb(S.ar,S.arBase);case 2:return tb(S.ad,S.base);case 4:return fm===2?S.asb/100:S.as;
    case 6:return tb(S.mr,S.mrBase);case 7:return 0;case 8:return S.cc/100;case 9:return S.cm;case 12:return tb(S.hp,S.hpBase);case 29:return S.let;default:return 0}};
ABX.dv=(ctx,n)=>{const v=ctx.sp.dv[(n||"").toLowerCase()];if(!v||!v.length)return 0;return v[Math.min(ctx.rank,v.length-1)]};
ABX.ev=(p,ctx)=>{if(p==null)return 0;if(typeof p==="number")return p;
  switch(p._){
    case "N":return ABX.dv(ctx,p.mDataValue);
    case "K":return p.mNumber||0;
    case "SN":return ABX.stat(ctx,p.mStat,p.mStatFormula)*ABX.dv(ctx,p.mDataValue);
    case "SC":return ABX.stat(ctx,p.mStat,p.mStatFormula)*(p.mCoefficient??1);
    case "SS":return ABX.stat(ctx,p.mStat,p.mStatFormula)*ABX.ev(p.mSubpart,ctx);
    case "S":return (p.mSubparts||[]).reduce((s,q)=>s+ABX.ev(q,ctx),0);
    case "X":return ABX.ev(p.mPart1,ctx)*ABX.ev(p.mPart2,ctx);
    case "LI":return (p.mStartValue||0)+((p.mEndValue||0)-(p.mStartValue||0))*(ctx.L-1)/17;
    case "LB":{let v=p.mLevel1Value||0,per=p.mInitialBonusPerLevel||0;const bps=(p.mBreakpoints||[]).slice().sort((a,b)=>a.mLevel-b.mLevel);
      for(let l=2;l<=ctx.L;l++){const bp=bps.find(b=>b.mLevel===l);if(bp){v+=bp.mAdditionalBonusAtThisLevel||0;if(bp.mBonusPerLevelAtAndAfter!=null)per=bp.mBonusPerLevelAtAndAfter}v+=per}return v}
    case "E":{const e=ctx.sp.eff[(p.mEffectIndex||1)-1];return e&&e.length?e[Math.min(ctx.rank,e.length-1)]:0}
    case "CL":{const v=(p.mSubparts||[]).reduce((s,q)=>s+ABX.ev(q,ctx),0);return Math.min(p.mCeiling??Infinity,Math.max(p.mFloor??-Infinity,v))}
    case "GP":return ABX.calc(ctx,p.mGameCalculation);
    case "BuffCounterByCoefficientCalculationPart":return (ctx.S.stacks||0)*(p.mCoefficient??1);
    case "BuffCounterByNamedDataValueCalculationPart":return (ctx.S.stacks||0)*ABX.dv(ctx,p.mDataValue);
    case "ByCharLevelFormulaCalculationPart":{const v=p.values||[];return v.length?v[Math.min(ctx.L,v.length-1)]:0}
    case "{ee18a47b}":{const a=ABX.dv(ctx,p.StartDataValue),b=ABX.dv(ctx,p.EndDataValue);return a+(b-a)*(ctx.L-1)/17}
    default:ctx.unk=1;return 0}};
ABX.calc=(ctx,name,depth=0)=>{const c=ctx.sp.calc[(name||"").toLowerCase()];if(!c||depth>6)return 0;
  if(c._==="GM")return ABX.calc(ctx,c.mModifiedGameCalculation,depth+1)*ABX.ev(c.mMultiplier,ctx);
  if(c._==="GC")return ABX.calc(ctx,c.mDefaultGameCalculation,depth+1);
  const s=(c.mFormulaParts||[]).reduce((a,q)=>a+ABX.ev(q,ctx),0);return c.mMultiplier?s*ABX.ev(c.mMultiplier,ctx):s};
/* one damage part: returns {raw, pctHP} where pctHP is a fraction of target max health */
ABX.part=(sp,part,rank,L,S)=>{const ctx={sp,rank,L,S};let v=sp.calc[part.c]?ABX.calc(ctx,part.c):ABX.dv(ctx,part.c);if(part.mul!=null)v*=part.mul;
  const c=sp.calc[part.c],asPct=(c&&c.mDisplayAsPercent)||part.pct;
  if(asPct){const f=(c&&c.mDisplayAsPercent)?v:(part.mul!=null?v/100:(v>1?v/100:v));return{raw:0,pct:f,unk:ctx.unk}}
  return{raw:v,pct:0,unk:ctx.unk}};
if(typeof module!=="undefined")module.exports=ABX;
