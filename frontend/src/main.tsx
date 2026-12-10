import "@fontsource-variable/instrument-sans";
import "@fontsource-variable/bodoni-moda";
import "./styles/tokens.css";
import "./styles/app.css";

import { useGSAP } from "@gsap/react";
import { createAsyncStoragePersister } from "@tanstack/query-async-storage-persister";
import { QueryClient } from "@tanstack/react-query";
import { PersistQueryClientProvider, removeOldestQuery } from "@tanstack/react-query-persist-client";
import gsap from "gsap";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { PERSIST_KEY } from "./api/client";

gsap.registerPlugin(useGSAP);

const DAY_MS = 24 * 60 * 60 * 1000;

// gcTime must be at least as long as the saved copy is kept, or restored pages would be dropped straight away.
const queryClient = new QueryClient({ defaultOptions: { queries: { gcTime: DAY_MS } } });

// The last data each page showed is saved in this browser, so a page opens at once with it while the fresh copy loads
// (the usual "syncing" indicator shows meanwhile). Cleared on sign-out; kept at most a day; the oldest page is dropped
// first if the browser's storage fills up.
let storage: Storage | undefined;
try {
  storage = window.localStorage;
} catch {
  storage = undefined;            // storage blocked: pages simply load from the server as before
}
const persister = createAsyncStoragePersister({ storage, key: PERSIST_KEY, throttleTime: 2000, retry: removeOldestQuery });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <PersistQueryClientProvider
      client={queryClient}
      persistOptions={{
        persister,
        maxAge: DAY_MS,
        buster: "3",
        dehydrateOptions: { shouldDehydrateQuery: (q) => q.state.status === "success" && q.queryKey[0] !== "/health" },
      }}
    >
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </PersistQueryClientProvider>
  </StrictMode>,
);
