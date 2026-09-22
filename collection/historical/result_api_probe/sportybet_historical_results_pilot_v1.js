(() => {
  "use strict";

  const VERSION =
    "SPORTYBET_HISTORICAL_RESULTS_PILOT_V1";

  const SEED_INVENTORY_SHA256 =
    "fd40ea32b784101b547d8fc2a9d17d5cd829e73d49bdb7b207af8e7e2c335b73";

  const GAME_IDS = ["14216","17550","23961","28664","30648","31483","32775","34411","35768","39650","41592","42566","43518","44207","45772","46282","46518","47992","48481","51525"];

  const PAGE_SIZE = 100;
  const MAX_PAGES_PER_GAMEID = 20;
  const REQUEST_DELAY_MS = 500;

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
      "VIRTUAL_FOOTBALL_AUTO — SPORTYBET HISTORICAL RESULTS PILOT V1"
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


    window.__VFA_HISTORICAL_PILOT_V1__ =
      archive;


    const stamp =
      completedAtUtc
        .replace(
          /[:.]/g,
          "-"
        );


    const filename =
      "VFA_historical_pilot_v1_" +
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
      "STATUS               : HISTORICAL_RESULTS_PILOT_COMPLETE"
    );

    console.log(
      "================================================================================================================"
    );
  }


  main();

})();
