/*
VIRTUAL_FOOTBALL_AUTO
Batch 7 exact-result browser collector.

Run inside Chrome DevTools on SportyBet while logged into:
https://www.sportybet.com/ke/results/

IMPORTANT:
- short gameId is used only to query the API
- settlement identity is exact full eventId
- no fuzzy matching
*/

(async () => {
  const TARGETS = [{"eventId":"sr:match:200026091414251","gameId":"32000","home":"SCF","away":"SGE"},{"eventId":"sr:match:200026091414252","gameId":"32432","home":"SCH","away":"SVW"},{"eventId":"sr:match:200026091414253","gameId":"32441","home":"RBL","away":"TSG"},{"eventId":"sr:match:200026091414254","gameId":"32667","home":"KOE","away":"BVB"},{"eventId":"sr:match:200026091414255","gameId":"32915","home":"BMG","away":"BMU"},{"eventId":"sr:match:200026091414256","gameId":"33108","home":"LEV","away":"MAI"},{"eventId":"sr:match:200026091414257","gameId":"34598","home":"VFB","away":"FCA"},{"eventId":"sr:match:200026091414258","gameId":"34610","home":"UNI","away":"SVE"},{"eventId":"sr:match:200026091414259","gameId":"34684","home":"HSV","away":"PAD"},{"eventId":"sr:match:200026091413330","gameId":"14216","home":"JUV","away":"ACM"},{"eventId":"sr:match:200026091413331","gameId":"14458","home":"TOR","away":"NAP"},{"eventId":"sr:match:200026091413332","gameId":"14486","home":"INT","away":"FIO"},{"eventId":"sr:match:200026091413333","gameId":"14658","home":"LAZ","away":"CAG"},{"eventId":"sr:match:200026091413334","gameId":"14933","home":"COM","away":"BFC"},{"eventId":"sr:match:200026091413335","gameId":"15134","home":"GEN","away":"VEN"},{"eventId":"sr:match:200026091413336","gameId":"15147","home":"MON","away":"ROM"},{"eventId":"sr:match:200026091413337","gameId":"15589","home":"SAS","away":"ATA"},{"eventId":"sr:match:200026091413338","gameId":"19090","home":"LEC","away":"UDI"},{"eventId":"sr:match:200026091413339","gameId":"28664","home":"FRO","away":"PAR"},{"eventId":"sr:match:200026091415252","gameId":"32764","home":"TRO","away":"AUX"},{"eventId":"sr:match:200026091415253","gameId":"34798","home":"MAN","away":"OLM"},{"eventId":"sr:match:200026091415254","gameId":"34951","home":"REN","away":"LIL"},{"eventId":"sr:match:200026091415255","gameId":"35009","home":"LYO","away":"LOR"},{"eventId":"sr:match:200026091415256","gameId":"35755","home":"B29","away":"PFC"},{"eventId":"sr:match:200026091415257","gameId":"36291","home":"TOU","away":"NCE"},{"eventId":"sr:match:200026091415258","gameId":"36604","home":"STR","away":"PSG"},{"eventId":"sr:match:200026091415259","gameId":"36606","home":"LEN","away":"LEH"},{"eventId":"sr:match:200026091415260","gameId":"37696","home":"AMO","away":"ANG"},{"eventId":"sr:match:200026091411330","gameId":"33690","home":"BRE","away":"IPS"},{"eventId":"sr:match:200026091411331","gameId":"33804","home":"CRY","away":"BOU"},{"eventId":"sr:match:200026091411332","gameId":"33974","home":"TOT","away":"COV"},{"eventId":"sr:match:200026091411333","gameId":"34021","home":"ARS","away":"AST"},{"eventId":"sr:match:200026091411334","gameId":"34149","home":"MUN","away":"NEW"},{"eventId":"sr:match:200026091411335","gameId":"34156","home":"MCI","away":"LIV"},{"eventId":"sr:match:200026091411336","gameId":"34192","home":"FUL","away":"LEE"},{"eventId":"sr:match:200026091411337","gameId":"34501","home":"CHE","away":"SUN"},{"eventId":"sr:match:200026091411338","gameId":"34586","home":"EVE","away":"NFO"},{"eventId":"sr:match:200026091411339","gameId":"34791","home":"BHA","away":"HUL"},{"eventId":"sr:match:200026091414266","gameId":"37088","home":"BMG","away":"FCA"},{"eventId":"sr:match:200026091415267","gameId":"35782","home":"AMO","away":"NCE"},{"eventId":"sr:match:200026091414269","gameId":"43923","home":"VFB","away":"KOE"},{"eventId":"sr:match:200026091414270","gameId":"43928","home":"SCH","away":"BVB"},{"eventId":"sr:match:200026091414272","gameId":"43936","home":"SCF","away":"UNI"},{"eventId":"sr:match:200026091414273","gameId":"43940","home":"PAD","away":"SVW"},{"eventId":"sr:match:200026091414274","gameId":"43941","home":"LEV","away":"FCA"},{"eventId":"sr:match:200026091414275","gameId":"43942","home":"MAI","away":"BMU"},{"eventId":"sr:match:200026091414277","gameId":"43949","home":"RBL","away":"SGE"}];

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
    batch: "BATCH7",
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

  window.__VFA_BATCH7_RESULTS__ = output;

  console.log("=".repeat(70));
  console.log("VIRTUAL_FOOTBALL_AUTO — BATCH7 RESULT COLLECTION");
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
    `Batch7_results_exact47_${stamp}.json`;

  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  setTimeout(
    () => URL.revokeObjectURL(objectUrl),
    5000
  );
})();
