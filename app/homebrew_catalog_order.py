"""Public SwitchNest projects with a published Switch 2 build."""
PUBLISHED_SWITCHNEST = (
    ('NS2xSNES9x','Emulation','blueshockz47/NS2xSNES9x'),
    ('NS2xUSBDirect','Tools','blueshockz47/NS2xUSBDirect'),
    ('NS2xZilla','Tools','blueshockz47/NS2xZilla'),
)
FIRST_PARTY = {repo.casefold() for _,_,repo in PUBLISHED_SWITCHNEST}
ORDER = ('SwitchNest', 'Emulation', 'Games', 'Tools', 'Streaming', 'Media', 'Fun', 'Other')


def group_cards(cards, category, query):
    groups={}
    matches=[item for item in cards if (category=='All' or item[1]==category)
             and query in (' '.join(item[:3])).casefold()]
    def group(item):
        return 'SwitchNest' if category=='All' and item[2].casefold() in FIRST_PARTY else item[1]
    matches.sort(key=lambda i: (ORDER.index(group(i)) if group(i) in ORDER else len(ORDER),i[0].casefold()))
    for item in matches:
        groups.setdefault(group(item),[]).append(item)
    return groups
