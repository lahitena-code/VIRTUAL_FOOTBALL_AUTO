/*
VIRTUAL_FOOTBALL_AUTO
Batch 13 exact-result browser collector.

Run inside Chrome DevTools on SportyBet while logged into:
https://www.sportybet.com/ke/results/

IMPORTANT:
- short gameId is used only to query the API
- settlement identity is exact full eventId
- no fuzzy matching
*/

(async () => {
  const TARGETS = [{"eventId":"sr:match:200026091511870","gameId":"30216","home":"BRE","away":"FUL"},{"eventId":"sr:match:200026091511871","gameId":"30291","home":"CHE","away":"BHA"},{"eventId":"sr:match:200026091511872","gameId":"31483","home":"AST","away":"CRY"},{"eventId":"sr:match:200026091511873","gameId":"33280","home":"SUN","away":"LIV"},{"eventId":"sr:match:200026091511874","gameId":"38459","home":"BOU","away":"IPS"},{"eventId":"sr:match:200026091511875","gameId":"41226","home":"LEE","away":"EVE"},{"eventId":"sr:match:200026091511876","gameId":"42272","home":"NFO","away":"MUN"},{"eventId":"sr:match:200026091511877","gameId":"44150","home":"COV","away":"MCI"},{"eventId":"sr:match:200026091511878","gameId":"46308","home":"HUL","away":"NEW"},{"eventId":"sr:match:200026091511879","gameId":"46330","home":"ARS","away":"TOT"},{"eventId":"sr:match:200026091512878","gameId":"46352","home":"RAY","away":"RSO"},{"eventId":"sr:match:200026091512879","gameId":"46355","home":"ALA","away":"SEV"},{"eventId":"sr:match:200026091512880","gameId":"46357","home":"CEL","away":"GET"},{"eventId":"sr:match:200026091512881","gameId":"46375","home":"VIL","away":"OSA"},{"eventId":"sr:match:200026091512882","gameId":"46376","home":"ESP","away":"VCF"},{"eventId":"sr:match:200026091512883","gameId":"46377","home":"RCD","away":"RBB"},{"eventId":"sr:match:200026091512884","gameId":"46389","home":"MCF","away":"BIL"},{"eventId":"sr:match:200026091512885","gameId":"46391","home":"LEV","away":"ELC"},{"eventId":"sr:match:200026091512886","gameId":"46392","home":"RMA","away":"RAC"},{"eventId":"sr:match:200026091512887","gameId":"46403","home":"ATM","away":"FCB"},{"eventId":"sr:match:200026091513894","gameId":"46421","home":"BFC","away":"MON"},{"eventId":"sr:match:200026091513895","gameId":"46430","home":"FRO","away":"SAS"},{"eventId":"sr:match:200026091513896","gameId":"46438","home":"NAP","away":"JUV"},{"eventId":"sr:match:200026091513897","gameId":"46440","home":"UDI","away":"GEN"},{"eventId":"sr:match:200026091513898","gameId":"46457","home":"COM","away":"TOR"},{"eventId":"sr:match:200026091513899","gameId":"46464","home":"VEN","away":"ROM"},{"eventId":"sr:match:200026091513900","gameId":"46469","home":"ATA","away":"LEC"},{"eventId":"sr:match:200026091513901","gameId":"46473","home":"ACM","away":"PAR"},{"eventId":"sr:match:200026091513902","gameId":"46478","home":"INT","away":"FIO"},{"eventId":"sr:match:200026091513903","gameId":"46489","home":"LAZ","away":"CAG"},{"eventId":"sr:match:200026091514686","gameId":"45944","home":"BMG","away":"SVW"},{"eventId":"sr:match:200026091514687","gameId":"45946","home":"FCA","away":"SCF"},{"eventId":"sr:match:200026091514688","gameId":"45948","home":"BVB","away":"SVE"},{"eventId":"sr:match:200026091514689","gameId":"45949","home":"PAD","away":"RBL"},{"eventId":"sr:match:200026091514690","gameId":"45964","home":"HSV","away":"BMU"},{"eventId":"sr:match:200026091514691","gameId":"45976","home":"VFB","away":"TSG"},{"eventId":"sr:match:200026091514692","gameId":"46199","home":"UNI","away":"SGE"},{"eventId":"sr:match:200026091514693","gameId":"46205","home":"LEV","away":"KOE"},{"eventId":"sr:match:200026091514694","gameId":"46206","home":"MAI","away":"SCH"},{"eventId":"sr:match:200026091514695","gameId":"46237","home":"FCA","away":"BMG"},{"eventId":"sr:match:200026091514696","gameId":"46252","home":"MAI","away":"SVW"},{"eventId":"sr:match:200026091514697","gameId":"46261","home":"LEV","away":"SCH"},{"eventId":"sr:match:200026091514698","gameId":"46263","home":"HSV","away":"SGE"},{"eventId":"sr:match:200026091514699","gameId":"46280","home":"PAD","away":"TSG"},{"eventId":"sr:match:200026091514700","gameId":"46282","home":"BVB","away":"KOE"},{"eventId":"sr:match:200026091514701","gameId":"46286","home":"UNI","away":"SCF"},{"eventId":"sr:match:200026091514702","gameId":"46536","home":"RBL","away":"SVE"},{"eventId":"sr:match:200026091514703","gameId":"46544","home":"VFB","away":"BMU"},{"eventId":"sr:match:200026091514708","gameId":"46734","home":"BMU","away":"TSG"},{"eventId":"sr:match:200026091514709","gameId":"46747","home":"BMG","away":"UNI"},{"eventId":"sr:match:200026091515696","gameId":"46207","home":"LEN","away":"LOR"},{"eventId":"sr:match:200026091515697","gameId":"46214","home":"LYO","away":"LIL"},{"eventId":"sr:match:200026091515698","gameId":"46221","home":"LEH","away":"NCE"},{"eventId":"sr:match:200026091515699","gameId":"46231","home":"STR","away":"AMO"},{"eventId":"sr:match:200026091515700","gameId":"46232","home":"ANG","away":"PFC"},{"eventId":"sr:match:200026091515701","gameId":"46233","home":"MAN","away":"REN"},{"eventId":"sr:match:200026091515702","gameId":"46234","home":"AUX","away":"B29"},{"eventId":"sr:match:200026091515703","gameId":"46518","home":"OLM","away":"TRO"},{"eventId":"sr:match:200026091515704","gameId":"46527","home":"PSG","away":"TOU"},{"eventId":"sr:match:200026091515713","gameId":"47289","home":"AMO","away":"NCE"}];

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
    batch: "BATCH13",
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

  window.__VFA_BATCH13_RESULTS__ = output;

  console.log("=".repeat(70));
  console.log("VIRTUAL_FOOTBALL_AUTO — BATCH13 RESULT COLLECTION");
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
    `Batch13_results_exact60_${stamp}.json`;

  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  setTimeout(
    () => URL.revokeObjectURL(objectUrl),
    5000
  );
})();
