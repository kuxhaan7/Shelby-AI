/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** Dev only: owner bearer token for the Vite dev server. Never read in a production build. */
  readonly VITE_OWNER_TOKEN?: string;
}
