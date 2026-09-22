(() => {
  "use strict";

  const VERSION =
    "SPORTYBET_DATE_RESULTS_COLLECTOR_V1";

  // ----------------------------------------------------------
  // PILOT DATE ONLY.
  // Later this becomes configurable for Jan -> Sep collection.
  // ----------------------------------------------------------

  const TARGET_DATE =
    "2026-09-09";

  const SPORT_ID =
    "sr:sport:202120001";

  const PAGE_SIZE =
    100;

  const MAX_PAGES =
    50;

  const REQUEST_DELAY_MS =
    500;

  const VIRTUAL_PREFIX =
    "sr:match:200026";

  const EAT_OFFSET =
    "+03:00";


  const sleep = ms =>
    new Promise(resolve =>
      setTimeout(resolve, ms)
    );


  function dayWindow(dateString) {

    const start =
      new Date(
        dateString +
        "T00:00:00" +
        EAT_OFFSET
      ).getTime();

    const end =
      new Date(
        dateString +
        "T23:59:59" +
        EAT_OFFSET
      ).getTime();

    if (
      !Number.isFinite(start) ||
      !Number.isFinite(end)
    ) {
      throw new Error(
        "Invalid TARGET_DATE"
      );
    }

    return {
      startTime: start,
      endTime: end
    };
  }


  function collectEvents(
    x,
    out = new Map()
  ) {

    if (Array.isArray(x)) {
      for (const v of x) {
        collectEvents(v, out);
      }

      return out;
    }

    if (
      x &&
      typeof x === "object"
    ) {

      if (
        x.eventId != null &&
        String(x.eventId)
          .startsWith(
            VIRTUAL_PREFIX
          )
      ) {

        const eventId =
          String(x.eventId);

        if (!out.has(eventId)) {
          out.set(eventId, x);
        }
      }

      for (
        const v
        of Object.values(x)
      ) {
        collectEvents(v, out);
      }
    }

    return out;
  }


  async function fetchPage(
    pageNum,
    startTime,
    endTime
  ) {

    const url =
      "factsCenter/eventResultList" +
      "?pageNum=" +
      pageNum +
      "&pageSize=" +
      PAGE_SIZE +
      "&sportId=" +
      encodeURIComponent(
        SPORT_ID
      ) +
      "&startTime=" +
      startTime +
      "&endTime=" +
      endTime;


    const startedAtUtc =
      new Date()
        .toISOString();

    try {

      const response =
        await fetch(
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
        json =
          JSON.parse(text);
      } catch (_) {}


      return {
        pageNum,
        startedAtUtc,
        finishedAtUtc:
          new Date()
            .toISOString(),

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
          json?.data?.totalNum
          ?? null,

        payload:
          json
      };

    } catch (err) {

      return {
        pageNum,
        startedAtUtc,
        finishedAtUtc:
          new Date()
            .toISOString(),

        ok: false,

        error:
          String(err),

        payload:
          null
      };
    }
  }


  function downloadJson(
    filename,
    obj
  ) {

    const blob =
      new Blob(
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
      URL.createObjectURL(
        blob
      );

    const a =
      document.createElement(
        "a"
      );

    a.href =
      url;

    a.download =
      filename;

    document.body
      .appendChild(a);

    a.click();

    a.remove();

    setTimeout(
      () =>
        URL.revokeObjectURL(
          url
        ),
      2000
    );
  }


  async function main() {

    const {
      startTime,
      endTime
    } = dayWindow(
      TARGET_DATE
    );


    console.log(
      "================================================================================================================"
    );

    console.log(
      "VIRTUAL_FOOTBALL_AUTO — DATE-BASED HISTORICAL RESULTS COLLECTOR V1"
    );

    console.log(
      "================================================================================================================"
    );

    console.log(
      "Target date          :",
      TARGET_DATE
    );

    console.log(
      "Timezone             : EAT UTC+03:00"
    );

    console.log(
      "StartTime            :",
      startTime
    );

    console.log(
      "EndTime              :",
      endTime
    );

    console.log(
      "Sport ID             :",
      SPORT_ID
    );

    console.log(
      "Page size            :",
      PAGE_SIZE
    );

    console.log(
      "SQLite access        : NONE"
    );

    console.log(
      "Historical DB import : NO"
    );

    console.log(
      "Phase-2 changed      : NO"
    );

    console.log("");


    const first =
      await fetchPage(
        1,
        startTime,
        endTime
      );


    if (
      !first.ok ||
      first.bizCode !== 10000 ||
      !first.payload
    ) {

      console.error(
        "FIRST PAGE FAILED:",
        first
      );

      return;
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


    if (
      calculatedPages >
      MAX_PAGES
    ) {

      throw new Error(
        "Calculated pages exceed safety limit: " +
        calculatedPages
      );
    }


    console.log(
      "TotalNum reported    :",
      totalNum
    );

    console.log(
      "Pages required       :",
      calculatedPages
    );


    const rawPages =
      [first];

    const events =
      collectEvents(
        first.payload
      );

    const failures =
      [];


    for (
      let pageNum = 2;
      pageNum <= calculatedPages;
      pageNum++
    ) {

      await sleep(
        REQUEST_DELAY_MS
      );


      const page =
        await fetchPage(
          pageNum,
          startTime,
          endTime
        );


      rawPages.push(
        page
      );


      if (
        !page.ok ||
        page.bizCode !== 10000 ||
        !page.payload
      ) {

        failures.push({
          pageNum,
          httpStatus:
            page.httpStatus
            ?? null,

          bizCode:
            page.bizCode
            ?? null,

          message:
            page.message
            ?? null,

          error:
            page.error
            ?? null
        });

      } else {

        collectEvents(
          page.payload,
          events
        );
      }


      console.log(
        `Progress page ${pageNum}/${calculatedPages}` +
        ` | uniqueVirtual=${events.size}` +
        ` | failures=${failures.length}`
      );
    }


    const eventRows =
      [...events.entries()]
      .map(
        ([eventId, obj]) => ({
          eventId,
          resultObject: obj
        })
      )
      .sort(
        (a, b) =>
          String(
            a.eventId
          ).localeCompare(
            String(
              b.eventId
            )
          )
      );


    const leagueCounts =
      {};

    for (const row of eventRows) {

      const league =
        row.resultObject
          ?.sport
          ?.category
          ?.name
        ?? "UNKNOWN";

      leagueCounts[league] =
        (
          leagueCounts[league]
          ?? 0
        ) + 1;
    }


    const completedAtUtc =
      new Date()
        .toISOString();


    const archive = {

      version:
        VERSION,

      mode:
        "READ_ONLY_DATE_BASED_HISTORICAL_COLLECTION",

      targetDate:
        TARGET_DATE,

      timezone:
        "EAT_UTC_PLUS_03",

      startTime,
      endTime,

      sportId:
        SPORT_ID,

      totalNumReported:
        totalNum,

      pagesRequired:
        calculatedPages,

      pagesFetched:
        rawPages.length,

      failures,

      uniqueVirtualEvents:
        eventRows.length,

      leagueCounts,

      virtualEvents:
        eventRows,

      rawPages,

      safeguards: {
        sqliteWrites: 0,
        historicalImport: false,
        phase2Changed: false,
        bookmakerOddsReconstructed:
          false
      }
    };


    window.__VFA_DATE_RESULTS_V1__ =
      archive;


    const stamp =
      completedAtUtc
        .replace(
          /[:.]/g,
          "-"
        );


    const filename =
      "VFA_date_results_" +
      TARGET_DATE +
      "_" +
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
      "DATE COLLECTION COMPLETE"
    );

    console.log(
      "Target date           :",
      TARGET_DATE
    );

    console.log(
      "TotalNum reported     :",
      totalNum
    );

    console.log(
      "Pages fetched         :",
      rawPages.length
    );

    console.log(
      "Failures              :",
      failures.length
    );

    console.log(
      "Unique virtual events :",
      eventRows.length
    );

    console.log(
      "League counts         :",
      leagueCounts
    );

    console.log(
      "Download              :",
      filename
    );

    console.log(
      "SQLite writes         : 0"
    );

    console.log(
      "Phase-2 changed       : NO"
    );

    console.log(
      "STATUS                : DATE_RESULTS_COLLECTION_COMPLETE"
    );

    console.log(
      "================================================================================================================"
    );
  }


  main();

})();
