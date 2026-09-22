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
  const TARGETS = [{"eventId":"sr:match:200026091414295","gameId":"31749","home":"HSV","away":"SVW"},{"eventId":"sr:match:200026091414297","gameId":"31772","home":"HSV","away":"SVW"},{"eventId":"sr:match:200026091414298","gameId":"33733","home":"BMU","away":"FCA"},{"eventId":"sr:match:200026091414299","gameId":"33754","home":"LEV","away":"KOE"},{"eventId":"sr:match:200026091414300","gameId":"33804","home":"BMG","away":"SCF"},{"eventId":"sr:match:200026091414301","gameId":"33953","home":"SCH","away":"VFB"},{"eventId":"sr:match:200026091414302","gameId":"33974","home":"PAD","away":"BVB"},{"eventId":"sr:match:200026091414303","gameId":"34013","home":"MAI","away":"SVE"},{"eventId":"sr:match:200026091414304","gameId":"34018","home":"RBL","away":"UNI"},{"eventId":"sr:match:200026091414305","gameId":"34021","home":"TSG","away":"SGE"},{"eventId":"sr:match:200026091415297","gameId":"34083","home":"LYO","away":"PFC"},{"eventId":"sr:match:200026091415298","gameId":"34149","home":"STR","away":"MAN"},{"eventId":"sr:match:200026091415299","gameId":"34156","home":"LIL","away":"OLM"},{"eventId":"sr:match:200026091415300","gameId":"34176","home":"REN","away":"TOU"},{"eventId":"sr:match:200026091415301","gameId":"34192","home":"B29","away":"TRO"},{"eventId":"sr:match:200026091415302","gameId":"34354","home":"LOR","away":"NCE"},{"eventId":"sr:match:200026091415303","gameId":"34411","home":"LEN","away":"AMO"},{"eventId":"sr:match:200026091415304","gameId":"34445","home":"LEH","away":"AUX"},{"eventId":"sr:match:200026091415305","gameId":"34501","home":"PSG","away":"ANG"},{"eventId":"sr:match:200026091411380","gameId":"34502","home":"ARS","away":"EVE"},{"eventId":"sr:match:200026091411381","gameId":"34586","home":"LIV","away":"BOU"},{"eventId":"sr:match:200026091411382","gameId":"34598","home":"BRE","away":"HUL"},{"eventId":"sr:match:200026091411383","gameId":"34610","home":"TOT","away":"CRY"},{"eventId":"sr:match:200026091411384","gameId":"34684","home":"FUL","away":"NEW"},{"eventId":"sr:match:200026091411385","gameId":"34791","home":"AST","away":"COV"},{"eventId":"sr:match:200026091411386","gameId":"34798","home":"LEE","away":"NFO"},{"eventId":"sr:match:200026091411387","gameId":"34876","home":"MCI","away":"BHA"},{"eventId":"sr:match:200026091411388","gameId":"34904","home":"IPS","away":"SUN"},{"eventId":"sr:match:200026091411389","gameId":"34951","home":"MUN","away":"CHE"},{"eventId":"sr:match:200026091412379","gameId":"35009","home":"SEV","away":"RCD"},{"eventId":"sr:match:200026091412380","gameId":"35137","home":"MCF","away":"ATM"},{"eventId":"sr:match:200026091412381","gameId":"35199","home":"ESP","away":"RSO"},{"eventId":"sr:match:200026091412382","gameId":"35212","home":"ELC","away":"CEL"},{"eventId":"sr:match:200026091412383","gameId":"35546","home":"RAC","away":"BIL"},{"eventId":"sr:match:200026091412384","gameId":"35651","home":"RAY","away":"FCB"},{"eventId":"sr:match:200026091412385","gameId":"35711","home":"RMA","away":"RBB"},{"eventId":"sr:match:200026091412386","gameId":"35720","home":"OSA","away":"GET"},{"eventId":"sr:match:200026091412387","gameId":"35744","home":"VIL","away":"VCF"},{"eventId":"sr:match:200026091412388","gameId":"35755","home":"ALA","away":"LEV"},{"eventId":"sr:match:200026091413390","gameId":"35768","home":"LAZ","away":"FRO"},{"eventId":"sr:match:200026091413391","gameId":"35782","home":"INT","away":"GEN"},{"eventId":"sr:match:200026091413392","gameId":"35825","home":"FIO","away":"ACM"},{"eventId":"sr:match:200026091413393","gameId":"35828","home":"CAG","away":"VEN"},{"eventId":"sr:match:200026091413394","gameId":"35831","home":"TOR","away":"UDI"},{"eventId":"sr:match:200026091413395","gameId":"35851","home":"MON","away":"COM"},{"eventId":"sr:match:200026091413396","gameId":"35884","home":"SAS","away":"LEC"},{"eventId":"sr:match:200026091413397","gameId":"35892","home":"ROM","away":"PAR"},{"eventId":"sr:match:200026091413398","gameId":"35944","home":"ATA","away":"BFC"},{"eventId":"sr:match:200026091413399","gameId":"36124","home":"NAP","away":"JUV"},{"eventId":"sr:match:200026091415313","gameId":"38756","home":"LEH","away":"OLM"},{"eventId":"sr:match:200026091413400","gameId":"39558","home":"TOR","away":"BFC"},{"eventId":"sr:match:200026091413401","gameId":"39578","home":"MON","away":"SAS"},{"eventId":"sr:match:200026091413402","gameId":"39582","home":"MON","away":"SAS"},{"eventId":"sr:match:200026091413405","gameId":"39633","home":"ROM","away":"ACM"},{"eventId":"sr:match:200026091413406","gameId":"39650","home":"ROM","away":"ACM"},{"eventId":"sr:match:200026091413409","gameId":"39713","home":"NAP","away":"FRO"},{"eventId":"sr:match:200026091413410","gameId":"39743","home":"NAP","away":"FRO"},{"eventId":"sr:match:200026091413416","gameId":"39939","home":"UDI","away":"PAR"},{"eventId":"sr:match:200026091413418","gameId":"39958","home":"UDI","away":"PAR"},{"eventId":"sr:match:200026091413421","gameId":"40628","home":"ATA","away":"JUV"}];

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
    batch: "BATCH8",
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

  window.__VFA_BATCH8_RESULTS__ = output;

  console.log("=".repeat(70));
  console.log("VIRTUAL_FOOTBALL_AUTO — BATCH8 RESULT COLLECTION");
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
    `Batch8_results_exact60_${stamp}.json`;

  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  setTimeout(
    () => URL.revokeObjectURL(objectUrl),
    5000
  );
})();
