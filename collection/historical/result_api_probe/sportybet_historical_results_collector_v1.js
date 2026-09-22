(() => {
  "use strict";

  const VERSION =
    "SPORTYBET_HISTORICAL_RESULTS_COLLECTOR_V1";

  const SEED_INVENTORY_SHA256 =
    "fd40ea32b784101b547d8fc2a9d17d5cd829e73d49bdb7b207af8e7e2c335b73";

  const GAME_IDS = ["14216","14458","14486","14658","14933","15006","15134","15147","15566","15589","17550","17576","17805","18151","19090","19815","19846","20092","20466","20632","21165","21262","21322","21545","23155","23961","23977","25340","25506","26127","26964","27001","27012","27019","27077","27128","27149","27162","27180","27241","27256","27396","27442","27608","27615","27629","27636","27857","28481","28562","28664","28864","28907","28991","29035","29074","29076","29168","29452","29544","29548","29563","29597","29703","29855","29893","29902","29919","30104","30132","30216","30291","30400","30583","30586","30648","30656","30735","30737","30891","30923","30924","31129","31197","31211","31292","31413","31483","31508","31749","31772","31978","32000","32132","32432","32436","32441","32443","32667","32764","32775","32834","32840","32915","33108","33124","33147","33280","33690","33733","33754","33804","33953","33974","33988","34013","34018","34021","34083","34149","34156","34176","34192","34213","34354","34382","34411","34445","34501","34502","34586","34598","34610","34684","34791","34798","34876","34904","34951","35009","35137","35199","35212","35505","35546","35649","35651","35711","35720","35744","35755","35768","35782","35825","35828","35831","35851","35884","35892","35944","36124","36291","36604","36606","37088","37696","38243","38459","38524","38756","38765","38766","39558","39578","39582","39633","39650","39713","39743","39939","39958","40265","40460","40501","40503","40550","40628","40758","41121","41130","41134","41204","41226","41308","41401","41436","41501","41521","41532","41555","41570","41592","41610","41773","41982","41987","41994","42040","42064","42085","42140","42153","42205","42210","42259","42271","42272","42280","42290","42309","42313","42324","42327","42334","42409","42440","42566","42582","42591","42599","42670","43093","43256","43280","43282","43283","43345","43350","43358","43363","43364","43365","43378","43387","43441","43456","43472","43479","43487","43515","43516","43518","43523","43628","43923","43928","43936","43940","43941","43942","43949","44021","44030","44063","44082","44083","44104","44107","44111","44114","44141","44143","44150","44155","44163","44203","44207","44210","44246","44253","44274","44278","44286","44298","44300","44301","44321","44325","44342","44517","44562","44564","44565","44568","44575","44576","44582","44589","44597","45472","45595","45772","45774","45781","45782","45944","45946","45948","45949","45964","45976","46088","46199","46205","46206","46207","46214","46221","46231","46232","46233","46234","46237","46252","46261","46263","46280","46282","46286","46289","46308","46330","46352","46355","46357","46375","46376","46377","46389","46391","46392","46403","46421","46430","46438","46440","46457","46464","46469","46473","46478","46489","46518","46527","46536","46544","46734","46747","46776","46908","46966","47016","47032","47054","47147","47219","47289","47530","47581","47629","47736","47864","47889","47900","47902","47946","47951","47992","47994","48000","48016","48046","48047","48054","48070","48078","48081","48082","48084","48171","48203","48207","48283","48420","48438","48439","48440","48444","48446","48456","48464","48477","48481","48560","48562","48563","48688","48689","48711","49188","49398","49897","49902","50419","50450","50515","50516","51394","51407","51408","51409","51410","51411","51412","51492","51493","51524","51525"];

  const PAGE_SIZE = 100;
  const MAX_PAGES_PER_GAMEID = 20;
  const REQUEST_DELAY_MS = 250;

  const VIRTUAL_PREFIX =
    "sr:match:200026";

  const sleep = ms =>
    new Promise(resolve => setTimeout(resolve, ms));


  function inferredDate(eventId) {
    const m = String(eventId).match(
      /^sr:match:200026(\d{2})(\d{2})/
    );

    if (!m) return null;

    return `2026-${m[1]}-${m[2]}`;
  }


  function collectEventObjects(
    x,
    out = new Map()
  ) {
    if (Array.isArray(x)) {
      for (const v of x) {
        collectEventObjects(v, out);
      }

      return out;
    }

    if (x && typeof x === "object") {
      if (x.eventId != null) {
        const eventId =
          String(x.eventId);

        if (!out.has(eventId)) {
          out.set(eventId, x);
        }
      }

      for (const v of Object.values(x)) {
        collectEventObjects(v, out);
      }
    }

    return out;
  }


  async function fetchPage(
    gameId,
    pageNum
  ) {
    const url =
      "factsCenter/eventResultList" +
      "?pageNum=" + pageNum +
      "&pageSize=" + PAGE_SIZE +
      "&gameId=" +
      encodeURIComponent(gameId);

    const startedAtUtc =
      new Date().toISOString();

    try {
      const response = await fetch(
        url,
        {
          method: "GET",
          credentials: "include",
          cache: "no-store",
          headers: {
            "Accept":
              "application/json, text/plain, */*"
          }
        }
      );

      const text =
        await response.text();

      let json = null;

      try {
        json = JSON.parse(text);
      } catch (_) {}

      return {
        gameId,
        pageNum,
        startedAtUtc,
        finishedAtUtc:
          new Date().toISOString(),
        httpStatus:
          response.status,
        ok:
          response.ok,
        finalUrl:
          response.url,
        textLength:
          text.length,
        bizCode:
          json?.bizCode ?? null,
        message:
          json?.message ?? null,
        totalNum:
          json?.data?.totalNum ?? null,
        payload:
          json
      };

    } catch (err) {
      return {
        gameId,
        pageNum,
        startedAtUtc,
        finishedAtUtc:
          new Date().toISOString(),
        httpStatus: null,
        ok: false,
        error: String(err),
        payload: null
      };
    }
  }


  function downloadJson(
    filename,
    obj
  ) {
    const blob = new Blob(
      [
        JSON.stringify(
          obj,
          null,
          2
        )
      ],
      {
        type:
          "application/json;charset=utf-8"
      }
    );

    const url =
      URL.createObjectURL(blob);

    const a =
      document.createElement("a");

    a.href = url;
    a.download = filename;

    document.body.appendChild(a);
    a.click();
    a.remove();

    setTimeout(
      () =>
        URL.revokeObjectURL(url),
      2000
    );
  }


  async function main() {

    console.log(
      "================================================================================================================"
    );

    console.log(
      "VIRTUAL_FOOTBALL_AUTO — SPORTYBET HISTORICAL RESULTS COLLECTOR V1"
    );

    console.log(
      "================================================================================================================"
    );

    console.log(
      "Mode                  : READ ONLY"
    );

    console.log(
      "Seed gameIds          :",
      GAME_IDS.length
    );

    console.log(
      "Page size             :",
      PAGE_SIZE
    );

    console.log(
      "Delay/request         :",
      REQUEST_DELAY_MS,
      "ms"
    );

    console.log(
      "SQLite access         : NONE"
    );

    console.log(
      "Phase-2 modification  : NO"
    );

    console.log(
      "Seed inventory SHA256 :",
      SEED_INVENTORY_SHA256
    );

    console.log("");


    const startedAtUtc =
      new Date().toISOString();

    const rawPages = [];

    const uniqueVirtual =
      new Map();

    const failures = [];

    let requests = 0;

    let paginatedGameIds = 0;


    for (
      let i = 0;
      i < GAME_IDS.length;
      i++
    ) {
      const gameId =
        GAME_IDS[i];

      const first =
        await fetchPage(
          gameId,
          1
        );

      requests++;

      rawPages.push(first);

      if (
        !first.ok ||
        first.bizCode !== 10000 ||
        !first.payload
      ) {
        failures.push({
          gameId,
          pageNum: 1,
          httpStatus:
            first.httpStatus,
          bizCode:
            first.bizCode,
          message:
            first.message,
          error:
            first.error ?? null
        });

      } else {

        const eventObjects =
          collectEventObjects(
            first.payload
          );

        for (
          const [eventId, obj]
          of eventObjects.entries()
        ) {
          if (
            eventId.startsWith(
              VIRTUAL_PREFIX
            )
          ) {
            if (
              !uniqueVirtual.has(
                eventId
              )
            ) {
              uniqueVirtual.set(
                eventId,
                {
                  eventId,
                  inferredDate:
                    inferredDate(
                      eventId
                    ),
                  discoveredViaGameId:
                    gameId,
                  resultObject:
                    obj
                }
              );
            }
          }
        }


        const totalNum =
          Number(
            first.totalNum ?? 0
          );

        const calculatedPages =
          totalNum > 0
            ? Math.ceil(
                totalNum /
                PAGE_SIZE
              )
            : 1;

        const maxPages =
          Math.min(
            Math.max(
              calculatedPages,
              1
            ),
            MAX_PAGES_PER_GAMEID
          );

        if (maxPages > 1) {
          paginatedGameIds++;
        }


        for (
          let pageNum = 2;
          pageNum <= maxPages;
          pageNum++
        ) {
          await sleep(
            REQUEST_DELAY_MS
          );

          const page =
            await fetchPage(
              gameId,
              pageNum
            );

          requests++;

          rawPages.push(page);

          if (
            !page.ok ||
            page.bizCode !== 10000 ||
            !page.payload
          ) {
            failures.push({
              gameId,
              pageNum,
              httpStatus:
                page.httpStatus,
              bizCode:
                page.bizCode,
              message:
                page.message,
              error:
                page.error ?? null
            });

            continue;
          }

          const pageEvents =
            collectEventObjects(
              page.payload
            );

          for (
            const [eventId, obj]
            of pageEvents.entries()
          ) {
            if (
              eventId.startsWith(
                VIRTUAL_PREFIX
              )
            ) {
              if (
                !uniqueVirtual.has(
                  eventId
                )
              ) {
                uniqueVirtual.set(
                  eventId,
                  {
                    eventId,
                    inferredDate:
                      inferredDate(
                        eventId
                      ),
                    discoveredViaGameId:
                      gameId,
                    resultObject:
                      obj
                  }
                );
              }
            }
          }
        }
      }


      if (
        i < GAME_IDS.length - 1
      ) {
        await sleep(
          REQUEST_DELAY_MS
        );
      }


      if (
        (i + 1) % 10 === 0 ||
        i + 1 === GAME_IDS.length
      ) {
        console.log(
          `Progress ${i + 1}/${GAME_IDS.length}` +
          ` | requests=${requests}` +
          ` | uniqueVirtual=${uniqueVirtual.size}` +
          ` | failures=${failures.length}`
        );
      }
    }


    const events =
      [...uniqueVirtual.values()]
      .sort(
        (a, b) =>
          String(a.eventId)
            .localeCompare(
              String(b.eventId)
            )
      );


    const dates =
      events
        .map(x => x.inferredDate)
        .filter(Boolean)
        .sort();


    const earliest =
      dates.length
        ? dates[0]
        : null;

    const latest =
      dates.length
        ? dates[
            dates.length - 1
          ]
        : null;


    const completedAtUtc =
      new Date().toISOString();


    const archive = {
      version:
        VERSION,

      mode:
        "READ_ONLY_HISTORICAL_COLLECTION",

      seedInventorySha256:
        SEED_INVENTORY_SHA256,

      startedAtUtc,
      completedAtUtc,

      seedGameIds:
        GAME_IDS.length,

      requestsMade:
        requests,

      paginatedGameIds,

      failures:
        failures,

      uniqueVirtualEvents:
        events.length,

      earliestInferredDate:
        earliest,

      latestInferredDate:
        latest,

      virtualEvents:
        events,

      rawPages:
        rawPages,

      safeguards: {
        sqliteWrites: 0,
        historicalImport: false,
        phase2Changed: false,
        bookmakerOddsReconstructed:
          false
      }
    };


    window.__VFA_HISTORICAL_RESULTS_V1__ =
      archive;


    const stamp =
      completedAtUtc
        .replace(
          /[:.]/g,
          "-"
        );


    const filename =
      "VFA_historical_results_v1_" +
      stamp +
      ".json";


    downloadJson(
      filename,
      archive
    );


    console.log("");
    console.log(
      "================================================================================================================"
    );

    console.log(
      "COLLECTION COMPLETE"
    );

    console.log(
      "Seed gameIds         :",
      GAME_IDS.length
    );

    console.log(
      "Requests made        :",
      requests
    );

    console.log(
      "Paginated gameIds    :",
      paginatedGameIds
    );

    console.log(
      "Failures             :",
      failures.length
    );

    console.log(
      "Unique virtual events:",
      events.length
    );

    console.log(
      "Earliest inferred    :",
      earliest
    );

    console.log(
      "Latest inferred      :",
      latest
    );

    console.log(
      "Download             :",
      filename
    );

    console.log(
      "SQLite writes        : 0"
    );

    console.log(
      "Phase-2 changed      : NO"
    );

    console.log(
      "STATUS               : HISTORICAL_RESULTS_COLLECTION_COMPLETE"
    );

    console.log(
      "================================================================================================================"
    );
  }


  main();

})();
