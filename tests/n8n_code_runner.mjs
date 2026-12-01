// Runs the JavaScript of an n8n Code node ("Run once for all items") outside n8n, for tests.
// Input on stdin: {"code", "input": [items], "nodes": {"Node name": [items]}, "static": {}}.
// It provides the parts of n8n's Code-node API the Privora workflows use: $input.all(), $('Node').first()/.all(),
// and $getWorkflowStaticData('global'). Output: {"output": [...items], "static": {...}}.
import { readFileSync } from 'node:fs';

const spec = JSON.parse(readFileSync(0, 'utf8'));
const staticData = spec.static || {};
const node = name => {
  const items = (spec.nodes || {})[name];
  if (!items) throw new Error(`The workflow code referred to a node the test did not provide: ${name}`);
  return { first: () => items[0], last: () => items[items.length - 1], all: () => items };
};
const input = { all: () => spec.input || [], first: () => (spec.input || [])[0] };
const body = `"use strict"; return (async () => {\n${spec.code}\n})();`;
const run = new Function('$input', '$', '$getWorkflowStaticData', body);
const output = await run(input, node, () => staticData);
process.stdout.write(JSON.stringify({ output, static: staticData }));
