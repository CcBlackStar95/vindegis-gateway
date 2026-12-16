import assert from "node:assert/strict";

import {
  openableServiceEndpoint,
  publicEndpointUrl,
} from "../src/utils/endpoints.js";

assert.equal(
  publicEndpointUrl("https://gateway.example/proxy-gateway/", "/elasticsearch"),
  "https://gateway.example/proxy-gateway/elasticsearch/",
);
assert.equal(
  publicEndpointUrl("https://gateway.example", "/elasticsearch/"),
  "https://gateway.example/elasticsearch/",
);
assert.equal(publicEndpointUrl("", "/elasticsearch"), "");
assert.equal(publicEndpointUrl("https://gateway.example", "elasticsearch"), "");
assert.equal(publicEndpointUrl("https://gateway.example", "/"), "https://gateway.example/");

const mixedService = {
  endpoints: [
    { name: "default", kind: "tcp", prefix: "/apache-age" },
    { name: "viewer", kind: "http", prefix: "/apache-age/viewer" },
  ],
};
assert.equal(openableServiceEndpoint(mixedService).prefix, "/apache-age/viewer");

const httpService = {
  endpoints: [
    { name: "default", kind: "tcp", prefix: "/svc" },
    { name: "api", kind: "http", prefix: "/svc/api" },
    { name: "ui", kind: "http", prefix: "/svc/ui" },
  ],
};
assert.equal(openableServiceEndpoint(httpService).prefix, "/svc/api");

assert.equal(
  openableServiceEndpoint({
    endpoints: [{ name: "default", kind: "tcp", prefix: "/only-tcp" }],
  }),
  null,
);

console.log("endpoint-url: passed - public route URLs are built safely.");
