/*
VIRTUAL_FOOTBALL_AUTO
Batch 8 exact-result browser collector.

Run inside Chrome DevTools on SportyBet while logged into:
https://www.sportybet.com/ke/results/

IMPORTANT:
- short gameId is used only to query the API
- settlement identity is exact full eventId
- no fuzzy matching
*/

(async () => {
  const TARGETS = [{"eventId":"sr:match:200026091412430","gameId":"44104","home":"ESP","away":"ELC"},{"eventId":"sr:match:200026091412431","gameId":"44107","home":"ESP","away":"ELC"},{"eventId":"sr:match:200026091412432","gameId":"44111","home":"GET","away":"ATM"},{"eventId":"sr:match:200026091412433","gameId":"44114","home":"GET","away":"ATM"},{"eventId":"sr:match:200026091412438","gameId":"44141","home":"OSA","away":"BIL"},{"eventId":"sr:match:200026091412439","gameId":"44143","home":"OSA","away":"BIL"},{"eventId":"sr:match:200026091412440","gameId":"44155","home":"FCB","away":"LEV"},{"eventId":"sr:match:200026091412441","gameId":"44163","home":"FCB","away":"LEV"},{"eventId":"sr:match:200026091412446","gameId":"44203","home":"RAY","away":"RAC"},{"eventId":"sr:match:200026091412447","gameId":"44207","home":"RAY","away":"RAC"},{"eventId":"sr:match:200026091415340","gameId":"43256","home":"PFC","away":"TRO"},{"eventId":"sr:match:200026091415341","gameId":"43280","home":"AUX","away":"AMO"},{"eventId":"sr:match:200026091415342","gameId":"43282","home":"LIL","away":"STR"},{"eventId":"sr:match:200026091415343","gameId":"43283","home":"OLM","away":"TOU"},{"eventId":"sr:match:200026091415344","gameId":"43345","home":"PSG","away":"LEN"},{"eventId":"sr:match:200026091415345","gameId":"43350","home":"LYO","away":"NCE"},{"eventId":"sr:match:200026091415346","gameId":"43358","home":"ANG","away":"MAN"},{"eventId":"sr:match:200026091415347","gameId":"43363","home":"LEH","away":"B29"},{"eventId":"sr:match:200026091415348","gameId":"43364","home":"LOR","away":"REN"},{"eventId":"sr:match:200026091413439","gameId":"43365","home":"NAP","away":"INT"},{"eventId":"sr:match:200026091413442","gameId":"44246","home":"CAG","away":"MON"},{"eventId":"sr:match:200026091413443","gameId":"44253","home":"CAG","away":"MON"},{"eventId":"sr:match:200026091413446","gameId":"44274","home":"BFC","away":"FRO"},{"eventId":"sr:match:200026091413447","gameId":"44278","home":"BFC","away":"FRO"},{"eventId":"sr:match:200026091413448","gameId":"44286","home":"PAR","away":"GEN"},{"eventId":"sr:match:200026091413454","gameId":"44298","home":"FIO","away":"LAZ"},{"eventId":"sr:match:200026091413455","gameId":"44300","home":"FIO","away":"LAZ"},{"eventId":"sr:match:200026091413456","gameId":"44301","home":"ATA","away":"LEC"},{"eventId":"sr:match:200026091413457","gameId":"44321","home":"ATA","away":"LEC"},{"eventId":"sr:match:200026091412448","gameId":"44325","home":"RBB","away":"RAC"},{"eventId":"sr:match:200026091412451","gameId":"44562","home":"ESP","away":"ALA"},{"eventId":"sr:match:200026091412452","gameId":"44564","home":"OSA","away":"ELC"},{"eventId":"sr:match:200026091412453","gameId":"44565","home":"OSA","away":"ELC"},{"eventId":"sr:match:200026091412456","gameId":"44568","home":"GET","away":"BIL"},{"eventId":"sr:match:200026091412457","gameId":"44575","home":"GET","away":"BIL"},{"eventId":"sr:match:200026091412458","gameId":"44576","home":"FCB","away":"CEL"},{"eventId":"sr:match:200026091412459","gameId":"44582","home":"FCB","away":"CEL"},{"eventId":"sr:match:200026091412461","gameId":"44589","home":"RAY","away":"MCF"},{"eventId":"sr:match:200026091412464","gameId":"44597","home":"RAY","away":"MCF"},{"eventId":"sr:match:200026091414352","gameId":"43378","home":"BMU","away":"RBL"},{"eventId":"sr:match:200026091414354","gameId":"43387","home":"MAI","away":"PAD"},{"eventId":"sr:match:200026091414355","gameId":"43441","home":"BVB","away":"UNI"},{"eventId":"sr:match:200026091414357","gameId":"43456","home":"FCA","away":"SCH"},{"eventId":"sr:match:200026091414358","gameId":"44342","home":"HSV","away":"KOE"},{"eventId":"sr:match:200026091415349","gameId":"43518","home":"ANG","away":"TRO"}];

  const sleep = ms =>
    new Promise(resolve => setTimeout(resolve, ms));

  function xhrJSON(url) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const startedAt = new Date().toISOString();

      xhr.open("GET", url, true);

      xhr.onload = () => {
        const finishedAt = new Date().toISOString();

        let parsed = null;
        try {
          parsed = JSON.parse(xhr.responseText);
        } catch (e) {}

        resolve({
          url,
          status: xhr.status,
          startedAt,
          finishedAt,
          text: xhr.responseText,
          json: parsed
        });
      };

      xhr.onerror = () =>
        reject(new Error("XHR failed: " + url));

      xhr.send();
    });
  }

  function findExactEvent(obj, wantedEventId) {
    let found = null;

    function walk(x) {
      if (found || x == null) return;

      if (Array.isArray(x)) {
        for (const v of x) {
          walk(v);
          if (found) return;
        }
        return;
      }

      if (typeof x === "object") {
        if (
          x.eventId !== undefined &&
          String(x.eventId) === String(wantedEventId)
        ) {
          found = x;
          return;
        }

        for (const v of Object.values(x)) {
          walk(v);
          if (found) return;
        }
      }
    }

    walk(obj);
    return found;
  }

  function findTotalNum(obj) {
    let result = null;

    function walk(x) {
      if (result !== null || x == null) return;

      if (Array.isArray(x)) {
        for (const v of x) walk(v);
        return;
      }

      if (typeof x === "object") {
        if (
          x.totalNum !== undefined &&
          Number.isFinite(Number(x.totalNum))
        ) {
          result = Number(x.totalNum);
          return;
        }

        for (const v of Object.values(x)) {
          walk(v);
          if (result !== null) return;
        }
      }
    }

    walk(obj);
    return result;
  }

  const rawRequests = [];
  const recovered = [];
  const missing = [];
  const errors = [];

  for (let i = 0; i < TARGETS.length; i++) {
    const t = TARGETS[i];

    console.log(
      `[${i + 1}/${TARGETS.length}]`,
      t.gameId,
      t.home + "-" + t.away
    );

    let exact = null;

    try {
      let pageNum = 1;
      let maxPages = 1;

      while (pageNum <= maxPages && pageNum <= 20) {
        const url =
          "/api/ke/factsCenter/eventResultList" +
          "?pageNum=" + pageNum +
          "&pageSize=100" +
          "&gameId=" + encodeURIComponent(t.gameId) +
          "&_t=" + Date.now();

        const r = await xhrJSON(url);

        rawRequests.push({
          targetEventId: t.eventId,
          targetGameId: t.gameId,
          pageNum,
          url: r.url,
          status: r.status,
          startedAt: r.startedAt,
          finishedAt: r.finishedAt,
          responseText: r.text
        });

        if (r.status !== 200 || !r.json) {
          throw new Error(
            `HTTP/JSON failure status=${r.status}`
          );
        }

        exact = findExactEvent(
          r.json,
          t.eventId
        );

        if (exact) break;

        if (pageNum === 1) {
          const totalNum = findTotalNum(r.json);

          if (
            totalNum !== null &&
            totalNum >= 0
          ) {
            maxPages = Math.max(
              1,
              Math.ceil(totalNum / 100)
            );
          }
        }

        pageNum++;
        await sleep(120);
      }

      if (exact) {
        recovered.push({
          target: t,
          exactEvent: exact
        });
      } else {
        missing.push(t);
      }

    } catch (err) {
      errors.push({
        target: t,
        error: String(err)
      });
    }

    await sleep(120);
  }

  const capturedAtUTC =
    new Date().toISOString();

  const output = {
    project: "VIRTUAL_FOOTBALL_AUTO",
    source: "SPORTYBET_EVENT_RESULT_LIST_BROWSER",
    batch: "BATCH9",
    capturedAtUTC,
    targetCount: TARGETS.length,
    recoveredCount: recovered.length,
    missingCount: missing.length,
    errorCount: errors.length,
    targets: TARGETS,
    recovered,
    missing,
    errors,
    rawRequests
  };

  window.__VFA_BATCH9_RESULTS__ = output;

  console.log("=".repeat(70));
  console.log("VIRTUAL_FOOTBALL_AUTO — BATCH9 RESULT COLLECTION");
  console.log("Targets    :", TARGETS.length);
  console.log("Recovered  :", recovered.length);
  console.log("Missing    :", missing.length);
  console.log("Errors     :", errors.length);
  console.log("Capture UTC:", capturedAtUTC);
  console.log("=".repeat(70));

  const blob = new Blob(
    [JSON.stringify(output, null, 2)],
    { type: "application/json" }
  );

  const objectUrl =
    URL.createObjectURL(blob);

  const anchor =
    document.createElement("a");

  const stamp =
    capturedAtUTC
      .replaceAll(":", "-")
      .replace(".", "-");

  anchor.href = objectUrl;
  anchor.download =
    `Batch9_results_exact45_${stamp}.json`;

  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  setTimeout(
    () => URL.revokeObjectURL(objectUrl),
    5000
  );
})();
