(async () => {
  "use strict";

  const START = 1767214800000; // 2026-01-01 00:00:00 EAT
  const END   = 1767301199000; // 2026-01-01 23:59:59 EAT
  const SPORT_ID = "sr:sport:202120001";
  const PAGE_SIZE = 100;

  async function getPage(pageNum) {
    const url =
      "factsCenter/eventResultList" +
      "?pageNum=" + pageNum +
      "&pageSize=" + PAGE_SIZE +
      "&sportId=" + encodeURIComponent(SPORT_ID) +
      "&startTime=" + START +
      "&endTime=" + END;

    const r = await fetch(url, {
      method: "GET",
      credentials: "include",
      cache: "no-store",
      headers: {
        "Accept": "application/json, text/plain, */*"
      }
    });

    return await r.json();
  }

  function collect(x, out = new Map()) {
    if (Array.isArray(x)) {
      for (const v of x) collect(v, out);
      return out;
    }

    if (x && typeof x === "object") {
      if (
        x.eventId != null &&
        x.sport?.id === SPORT_ID
      ) {
        out.set(String(x.eventId), x);
      }

      for (const v of Object.values(x)) {
        collect(v, out);
      }
    }

    return out;
  }

  const first = await getPage(1);
  const totalNum = Number(first?.data?.totalNum ?? 0);
  const pages = Math.ceil(totalNum / PAGE_SIZE);

  const events = collect(first);

  for (let p = 2; p <= pages; p++) {
    await new Promise(r => setTimeout(r, 500));
    collect(await getPage(p), events);
  }

  const prefixCounts = {};
  const categoryCounts = {};

  for (const [eventId, obj] of events) {
    const m = eventId.match(/^sr:match:(\d{6})/);
    const prefix = m ? m[1] : "OTHER";

    prefixCounts[prefix] =
      (prefixCounts[prefix] || 0) + 1;

    const category =
      obj?.sport?.category?.name || "UNKNOWN";

    categoryCounts[category] =
      (categoryCounts[category] || 0) + 1;
  }

  console.log("====================================================");
  console.log("JAN 01 VFOOTBALL PREFIX DIAGNOSTIC");
  console.log("====================================================");
  console.log("SportyBet totalNum       :", totalNum);
  console.log("Unique sport-id events   :", events.size);
  console.log("Pages fetched            :", pages);
  console.log("Event-ID prefix counts   :", prefixCounts);
  console.log("Category counts          :", categoryCounts);
  console.log(
    "Non-200026 count         :",
    [...events.keys()]
      .filter(x => !x.startsWith("sr:match:200026"))
      .length
  );
  console.log(
    "Sample non-200026 IDs    :",
    [...events.keys()]
      .filter(x => !x.startsWith("sr:match:200026"))
      .slice(0, 20)
  );
  console.log("SQLite writes            : 0");
  console.log("STATUS                   : JAN01_PREFIX_DIAGNOSTIC_COMPLETE");
})();
