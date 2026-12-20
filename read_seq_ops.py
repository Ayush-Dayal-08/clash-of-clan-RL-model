import json, glob

fnames = [
    'sequences/only builder fix left.json',
    'sequences/single wall upgrade.json',
    'sequences/trial wall hv.json',
    'sequences/vips/home village dump farming.json',
    'sequences/vips/quick farming builder base(with dumping).json'
]

for fname in fnames:
    try:
        with open(fname, 'r', encoding='utf-8') as f:
            data = json.load(f)
        actions = data.get('actions', [])
        print(f"=== {fname} ({len(actions)} actions) ===")
        for i, a in enumerate(actions):
            t = a.get('action_type', a.get('type'))
            x, y = a.get('x'), a.get('y')
            d = a.get('desc', '')
            name = a.get('name', '')
            # Look for clicks near top center (builder banner) or bottom right (builder menu)
            print(f"  Op {i+1}: type={t} pos=({x}, {y}) delay={a.get('delay_to_next')} name='{name}' desc='{d}'")
    except Exception as e:
        print(f"Error {fname}: {e}")
