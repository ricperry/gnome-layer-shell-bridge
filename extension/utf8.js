const encoder = new TextEncoder();
export function chars(text, offset) {
    const data = encoder.encode(text);
    if (offset < 0 || offset > data.length) throw Error('UTF-8 offset out of bounds');
    return Array.from(new TextDecoder('utf-8', {fatal: true}).decode(data.subarray(0, offset))).length;
}
export function bytes(text, offset) {
    const points = Array.from(text);
    if (offset < 0 || offset > points.length) throw Error('character offset out of bounds');
    return encoder.encode(points.slice(0, offset).join('')).length;
}
