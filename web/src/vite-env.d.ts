/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_FLOWGENIX_API?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
