import {Context,Service} from '../vendor/cordis.mjs';
import {execFile} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {promisify} from 'node:util';

const run=promisify(execFile);
const root=fileURLToPath(new URL('../',import.meta.url));

class LogicSynthesis extends Service {
  constructor(ctx) { super(ctx,'logicSynthesis'); }
  async invoke(action) {
    if (!['smoke','identity','baseline','simulate'].includes(action)) throw new Error('Unknown LogicPilot action');
    const python=process.env.LOGICPILOT_PYTHON??(process.platform==='win32'?'python':'python3');
    const result=await run(python,['-B','-m','logicpilot.cli',action],
      {cwd:root,timeout:600000,maxBuffer:1024*1024});
    return JSON.parse(result.stdout);
  }
}
const ctx=new Context();
await ctx.plugin(LogicSynthesis);
try {
  const result=await ctx.logicSynthesis.invoke(process.argv[2]??'smoke');
  console.log(JSON.stringify(result,null,2));
} catch(error) {
  console.error((error.stderr || error.message).trim().slice(0,1000));
  process.exitCode=2;
}
