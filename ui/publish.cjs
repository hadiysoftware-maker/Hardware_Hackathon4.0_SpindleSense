// Publish dependencies before atomically replacing the entry point.
const fs = require('node:fs');
const path = require('node:path');
const out = path.join(__dirname, 'out');
const dest = path.join(__dirname, '..', 'dashboard');
fs.mkdirSync(dest, {recursive:true});
for (const entry of fs.readdirSync(out)) {
  if (entry !== 'index.html') fs.cpSync(path.join(out, entry), path.join(dest, entry), {recursive:true});
}
const temp = path.join(dest, 'index.html.tmp');
fs.copyFileSync(path.join(out, 'index.html'), temp);
fs.renameSync(temp, path.join(dest, 'index.html'));
console.log('Published Next.js dashboard');
