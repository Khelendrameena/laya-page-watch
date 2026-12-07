# Laya Page Watch 👀

Ek app jo **Chromium browser** kholta hai — tum jo bhi page kholo, uska text
**real-time** nikalta hai (page par naya text add ho to wo bhi turant), aur
**Laya model** (`convaiinnovations/laya-multilingual`) use process karke
batata hai:

> Is page par baat **👨 MAN** ki ho rahi hai, **👩 WOMAN** ki, **🟣 MIXED**
> (dono ki), ya **⚪ NEUTRAL** (kisi ki nahi)?

## Kaise chalta hai

1. **Browser** — Playwright se ek asli Chromium window khulti hai. Tum
   normal browsing karo — koi bhi site, kitne bhi tab.
2. **Real-time text** — har page me ek MutationObserver baitha hai: naya
   text add/update hote hi queue me. Saath me har 1 second `innerText` ka
   line-diff — jo observer miss kare, wo isse pakda jata hai.
3. **Laya classify** — naya text jama hote hi (≥350 chars, ya 8 sec me
   jo bhi aaya) Laya ko typed questions jaate hain:
   - choice: text mainly kis ke baare me hai — man / woman / both / neither
   - noul ×2: P(mainly about a man), P(mainly about a woman)
   - Final score = **0.6 × Laya + 0.4 × keyword heuristic** (English +
     Hinglish + Hindi words). Laya load na ho to heuristic-only chalta
     hai aur dashboard par engine saaf likha dikhta hai.
4. **Dashboard** — http://localhost:8400 par live verdict badge, Man/Woman
   bars, session ka overall verdict aur har chunk ka log.

## Chalao

```bash
bash run.sh
```

Pehli baar venv + packages + Chromium + Laya model (~1.3 GB) download
hoga. Phir:

- Chromium window khud khulegi (Google se start)
- Dashboard browser me kholo: **http://localhost:8400**
- Band karna: terminal me `Ctrl+C`

### Options (env vars)

```bash
START_URL=https://news.google.com bash run.sh   # dusra start page
LAYA_MOCK=1 bash run.sh                          # bina model ke plumbing test
```

## Test

```bash
LAYA_MOCK=1 python tests/test_classifier.py     # heuristic + mock tests
# E2E: app chalao, Chromium me testpage.html kholo — pehle MAN verdict
# (cricket wala text), phir 3-3 sec par WOMAN wale chunks add hote hain
```

## Limits (imaandari se)

- Laya ek chhota 322M model hai, uncalibrated — verdict ek strong signal
  hai, guarantee nahi. Isiliye heuristic blend aur probabilities dono
  dashboard par dikhte hain.
- Sirf **visible text** classify hota hai — images/canvas ke andar ka
  text nahi.
- Chromium Playwright wala bundled build hai; tumhara normal Chrome
  profile/history isse alag rehta hai.
