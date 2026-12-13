// Log eval and Function construction in node programs in the room.
const fs = require("fs");
const note = (t) => {
  try { fs.appendFileSync("/tmp/room-dyn.log", t + "\n"); } catch (e) {}
};
const realEval = globalThis.eval;
globalThis.eval = function (x) { note("node eval"); return realEval(x); };
const RealFunction = globalThis.Function;
globalThis.Function = new Proxy(RealFunction, {
  construct(target, args) {
    note("node Function");
    return Reflect.construct(target, args);
  },
  apply(target, thisArg, args) {
    note("node Function");
    return Reflect.apply(target, thisArg, args);
  },
});
