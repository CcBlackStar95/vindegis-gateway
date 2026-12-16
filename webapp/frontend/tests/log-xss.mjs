import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { renderToString } from "@vue/server-renderer";
import { createServer } from "vite";
import { createSSRApp, h } from "vue";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const payload = '<script>window.__xss=1</script><img src=x onerror="window.__xss=2">';
const escapedPayload =
  "&lt;script&gt;window.__xss=1&lt;/script&gt;&lt;img src=x onerror=&quot;window.__xss=2&quot;&gt;";

function assert(condition, message, html) {
  if (!condition) {
    throw new Error(`${message}\nRendered HTML: ${html}`);
  }
}

let server;
try {
  server = await createServer({
    root,
    logLevel: "error",
    appType: "custom",
    server: { middlewareMode: true },
  });

  const { default: LogOutput } = await server.ssrLoadModule("/src/components/LogOutput.vue");
  const app = createSSRApp({ render: () => h(LogOutput, { text: payload }) });
  const html = await renderToString(app);

  assert(
    html.includes("&lt;script&gt;"),
    "Expected the rendered HTML to contain the escaped &lt;script&gt; text.",
    html,
  );
  assert(
    html.includes(escapedPayload),
    "Expected the escaped payload text to be present in the rendered HTML.",
    html,
  );
  assert(
    !html.includes("<script"),
    "Rendered HTML contains a literal <script element, so the log payload was not escaped.",
    html,
  );
  assert(
    !html.includes("<img"),
    "Rendered HTML contains a literal <img element, so the log payload was not escaped.",
    html,
  );

  console.log("log-xss: passed - log text is HTML-escaped and no script/img elements render.");
} catch (err) {
  console.error(`log-xss: FAILED - ${err?.message || err}`);
  process.exitCode = 1;
} finally {
  if (server) {
    await server.close();
  }
}
