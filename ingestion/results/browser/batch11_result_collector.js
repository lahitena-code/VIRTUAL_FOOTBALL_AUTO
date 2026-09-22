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
  const TARGETS = [{"eventId":"sr:match:200026091512798","gameId":"15006","home":"ELC","away":"RCD"},{"eventId":"sr:match:200026091512799","gameId":"15566","home":"SEV","away":"RAY"},{"eventId":"sr:match:200026091512800","gameId":"18151","home":"FCB","away":"VIL"},{"eventId":"sr:match:200026091512801","gameId":"19846","home":"GET","away":"RAC"},{"eventId":"sr:match:200026091512802","gameId":"21262","home":"RMA","away":"ATM"},{"eventId":"sr:match:200026091512803","gameId":"21322","home":"ALA","away":"LEV"},{"eventId":"sr:match:200026091512804","gameId":"21545","home":"RBB","away":"MCF"},{"eventId":"sr:match:200026091512805","gameId":"23961","home":"VCF","away":"BIL"},{"eventId":"sr:match:200026091512806","gameId":"23977","home":"OSA","away":"ESP"},{"eventId":"sr:match:200026091512807","gameId":"27001","home":"RSO","away":"CEL"},{"eventId":"sr:match:200026091513814","gameId":"46280","home":"TOR","away":"BFC"},{"eventId":"sr:match:200026091513815","gameId":"46282","home":"JUV","away":"COM"},{"eventId":"sr:match:200026091513816","gameId":"46286","home":"PAR","away":"VEN"},{"eventId":"sr:match:200026091513817","gameId":"46289","home":"ATA","away":"NAP"},{"eventId":"sr:match:200026091513818","gameId":"46330","home":"SAS","away":"LEC"},{"eventId":"sr:match:200026091513819","gameId":"46352","home":"CAG","away":"INT"},{"eventId":"sr:match:200026091513820","gameId":"46355","home":"ACM","away":"UDI"},{"eventId":"sr:match:200026091513821","gameId":"46375","home":"GEN","away":"LAZ"},{"eventId":"sr:match:200026091513822","gameId":"46376","home":"ROM","away":"FRO"},{"eventId":"sr:match:200026091513823","gameId":"46377","home":"MON","away":"FIO"},{"eventId":"sr:match:200026091514623","gameId":"46389","home":"PAD","away":"FCA"},{"eventId":"sr:match:200026091514624","gameId":"46391","home":"BMU","away":"RBL"},{"eventId":"sr:match:200026091514625","gameId":"46392","home":"SCF","away":"LEV"},{"eventId":"sr:match:200026091514626","gameId":"46403","home":"KOE","away":"VFB"},{"eventId":"sr:match:200026091514627","gameId":"46421","home":"SVW","away":"UNI"},{"eventId":"sr:match:200026091514628","gameId":"46430","home":"SGE","away":"BVB"},{"eventId":"sr:match:200026091514629","gameId":"46438","home":"SVE","away":"TSG"},{"eventId":"sr:match:200026091514630","gameId":"46440","home":"SCH","away":"HSV"},{"eventId":"sr:match:200026091514631","gameId":"46457","home":"BMG","away":"MAI"}];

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
    batch: "BATCH11",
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

  window.__VFA_BATCH11_RESULTS__ = output;

  console.log("=".repeat(70));
  console.log("VIRTUAL_FOOTBALL_AUTO — BATCH11 RESULT COLLECTION");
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
    `Batch11_results_exact29_${stamp}.json`;

  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  setTimeout(
    () => URL.revokeObjectURL(objectUrl),
    5000
  );
})();
