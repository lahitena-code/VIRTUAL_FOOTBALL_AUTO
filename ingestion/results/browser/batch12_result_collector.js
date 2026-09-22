/*
VIRTUAL_FOOTBALL_AUTO
Batch 12 exact-result browser collector.

Run inside Chrome DevTools on SportyBet while logged into:
https://www.sportybet.com/ke/results/

IMPORTANT:
- short gameId is used only to query the API
- settlement identity is exact full eventId
- no fuzzy matching
*/

(async () => {
  const TARGETS = [{"eventId":"sr:match:200026091511830","gameId":"17576","home":"SUN","away":"MCI"},{"eventId":"sr:match:200026091511831","gameId":"19815","home":"NFO","away":"CHE"},{"eventId":"sr:match:200026091511832","gameId":"20092","home":"NEW","away":"IPS"},{"eventId":"sr:match:200026091511833","gameId":"20466","home":"COV","away":"BOU"},{"eventId":"sr:match:200026091511834","gameId":"20632","home":"BRE","away":"TOT"},{"eventId":"sr:match:200026091511835","gameId":"42309","home":"FUL","away":"BHA"},{"eventId":"sr:match:200026091511836","gameId":"42313","home":"LIV","away":"CRY"},{"eventId":"sr:match:200026091511837","gameId":"42324","home":"MUN","away":"EVE"},{"eventId":"sr:match:200026091511838","gameId":"42327","home":"HUL","away":"ARS"},{"eventId":"sr:match:200026091511839","gameId":"42334","home":"LEE","away":"AST"},{"eventId":"sr:match:200026091512828","gameId":"40460","home":"ELC","away":"VCF"},{"eventId":"sr:match:200026091512829","gameId":"40501","home":"FCB","away":"BIL"},{"eventId":"sr:match:200026091512830","gameId":"40503","home":"OSA","away":"RBB"},{"eventId":"sr:match:200026091512831","gameId":"40550","home":"LEV","away":"CEL"},{"eventId":"sr:match:200026091512832","gameId":"40758","home":"RMA","away":"VIL"},{"eventId":"sr:match:200026091512833","gameId":"41121","home":"SEV","away":"RAC"},{"eventId":"sr:match:200026091512834","gameId":"41130","home":"RAY","away":"RCD"},{"eventId":"sr:match:200026091512835","gameId":"41134","home":"ATM","away":"ESP"},{"eventId":"sr:match:200026091512836","gameId":"41308","home":"RSO","away":"GET"},{"eventId":"sr:match:200026091512837","gameId":"41401","home":"ALA","away":"MCF"},{"eventId":"sr:match:200026091513844","gameId":"41436","home":"GEN","away":"MON"},{"eventId":"sr:match:200026091513845","gameId":"41501","home":"UDI","away":"FRO"},{"eventId":"sr:match:200026091513846","gameId":"41521","home":"VEN","away":"LAZ"},{"eventId":"sr:match:200026091513847","gameId":"41532","home":"ROM","away":"SAS"},{"eventId":"sr:match:200026091513848","gameId":"41555","home":"ATA","away":"COM"},{"eventId":"sr:match:200026091513849","gameId":"41570","home":"PAR","away":"LEC"},{"eventId":"sr:match:200026091513850","gameId":"41592","home":"NAP","away":"BFC"},{"eventId":"sr:match:200026091513851","gameId":"41610","home":"ACM","away":"INT"},{"eventId":"sr:match:200026091513852","gameId":"41773","home":"TOR","away":"CAG"},{"eventId":"sr:match:200026091513853","gameId":"41982","home":"JUV","away":"FIO"},{"eventId":"sr:match:200026091514650","gameId":"38765","home":"FCA","away":"VFB"},{"eventId":"sr:match:200026091514651","gameId":"38766","home":"BMG","away":"RBL"},{"eventId":"sr:match:200026091514652","gameId":"41987","home":"SGE","away":"KOE"},{"eventId":"sr:match:200026091514653","gameId":"41994","home":"UNI","away":"HSV"},{"eventId":"sr:match:200026091514654","gameId":"42040","home":"SVW","away":"TSG"},{"eventId":"sr:match:200026091514655","gameId":"42064","home":"SCF","away":"SVE"},{"eventId":"sr:match:200026091514656","gameId":"42085","home":"PAD","away":"LEV"},{"eventId":"sr:match:200026091514657","gameId":"42140","home":"SCH","away":"BMU"},{"eventId":"sr:match:200026091514658","gameId":"42153","home":"MAI","away":"BVB"},{"eventId":"sr:match:200026091514659","gameId":"42271","home":"SVW","away":"BMU"},{"eventId":"sr:match:200026091514660","gameId":"42280","home":"SCF","away":"KOE"},{"eventId":"sr:match:200026091514661","gameId":"42290","home":"FCA","away":"TSG"},{"eventId":"sr:match:200026091514662","gameId":"43456","home":"SCH","away":"SGE"},{"eventId":"sr:match:200026091514663","gameId":"43472","home":"PAD","away":"HSV"},{"eventId":"sr:match:200026091514664","gameId":"43479","home":"LEV","away":"BVB"},{"eventId":"sr:match:200026091514665","gameId":"43516","home":"UNI","away":"VFB"},{"eventId":"sr:match:200026091514666","gameId":"43518","home":"MAI","away":"RBL"},{"eventId":"sr:match:200026091514667","gameId":"43628","home":"BMG","away":"SVE"},{"eventId":"sr:match:200026091514668","gameId":"44082","home":"FCA","away":"BMU"},{"eventId":"sr:match:200026091514669","gameId":"44083","home":"BMG","away":"KOE"},{"eventId":"sr:match:200026091515660","gameId":"42205","home":"PFC","away":"TRO"},{"eventId":"sr:match:200026091515661","gameId":"42210","home":"TOU","away":"NCE"},{"eventId":"sr:match:200026091515662","gameId":"42259","home":"AUX","away":"OLM"},{"eventId":"sr:match:200026091515663","gameId":"42409","home":"LEN","away":"AMO"},{"eventId":"sr:match:200026091515664","gameId":"42440","home":"STR","away":"MAN"},{"eventId":"sr:match:200026091515665","gameId":"42566","home":"PSG","away":"LYO"},{"eventId":"sr:match:200026091515666","gameId":"42582","home":"LOR","away":"LIL"},{"eventId":"sr:match:200026091515667","gameId":"42591","home":"B29","away":"REN"},{"eventId":"sr:match:200026091515668","gameId":"42599","home":"ANG","away":"LEH"},{"eventId":"sr:match:200026091515677","gameId":"44517","home":"ANG","away":"AMO"}];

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
    batch: "BATCH12",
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

  window.__VFA_BATCH12_RESULTS__ = output;

  console.log("=".repeat(70));
  console.log("VIRTUAL_FOOTBALL_AUTO — BATCH12 RESULT COLLECTION");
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
    `Batch12_results_exact60_${stamp}.json`;

  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();

  setTimeout(
    () => URL.revokeObjectURL(objectUrl),
    5000
  );
})();
