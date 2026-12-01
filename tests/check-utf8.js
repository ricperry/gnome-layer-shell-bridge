import {chars, bytes} from '../extension/utf8.js';
const text = 'é😀漢';
if (chars(text, 6) !== 2 || bytes(text, 2) !== 6 || bytes(text, 3) !== 9)
    throw Error('byte/codepoint conversion must not use UTF-16 units');
for (const at of [-1, 1, 3, 4, 5, 8, 10]) {
    let rejected = false;
    try {chars(text, at);} catch (_) {rejected = true;}
    if (!rejected) throw Error('invalid byte boundary accepted: '+at);
}
print('PASS: UTF-8 byte/codepoint boundaries including astral characters');
