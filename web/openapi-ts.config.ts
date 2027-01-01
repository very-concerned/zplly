import { defineConfig } from "@hey-api/openapi-ts";

const output = process.env["ZPLLY_API_OUTPUT"] ?? "src/api/generated";

export default defineConfig({
  input: "openapi.json",
  output: {
    path: output,
    header: "// @ts-nocheck",
  },
});
