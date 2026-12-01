"""Bounded admin-defined prompt extraction; data mappings, never executable code."""
import json,re
FIELDS={'aspect_ratio','size','width','height','resolution','output_megapixels','output_format','seed','guidance_scale','num_inference_steps'}
BLOCKED={'prompt','model','api_key','token','authorization','headers','url','endpoint'}
def validate_rules(value):
    import regex
    rows=json.loads(value) if isinstance(value,str) else value
    if not isinstance(rows,list) or len(rows)>64:raise ValueError('Use at most 64 extraction rules.')
    result=[]
    for n,row in enumerate(rows):
        if not isinstance(row,dict):raise ValueError('Each rule must be a mapping.')
        pattern=str(row.get('pattern') or '').strip();target=str(row.get('target') or 'aspect_ratio')
        if not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_]{0,63}',target) or target.lower() in BLOCKED:raise ValueError('Choose a parameter field, not a credential, prompt or endpoint.')
        mode=row.get('mode','command')
        if mode not in {'command','regex'}:raise ValueError('Rule match type must be command or regex.')
        if not pattern or len(pattern)>512:raise ValueError('Enter a rule pattern up to 512 characters.')
        if mode=='command' and not re.fullmatch(r'--[A-Za-z][A-Za-z0-9_-]{0,40}',pattern):raise ValueError('Command examples: --ar, --ratio, --quality.')
        if mode=='regex':
            try:compiled=regex.compile(pattern,regex.I)
            except regex.error as e:raise ValueError('Invalid regular expression: '+str(e)) from e
            if not compiled.groups and not str(row.get('value') or ''):raise ValueError('Regex needs a capture group or a fixed value.')
        kind=row.get('type','text')
        if kind not in {'text','number','integer','boolean','ratio'}:raise ValueError('Unsupported value type.')
        result.append({'name':str(row.get('name') or 'Rule '+str(n+1))[:100],'mode':mode,'pattern':pattern,'target':target,'type':kind,'value':str(row.get('value') or '')[:200],'enabled':bool(row.get('enabled',True)),'remove':bool(row.get('remove',mode=='command'))})
    return result

def extract_rules(prompt,rules):
    import regex
    text=str(prompt);params={};matches=[]
    for row in validate_rules(rules):
        if not row['enabled']:continue
        pattern=row['pattern'] if row['mode']=='regex' else r'(?<!\w)'+regex.escape(row['pattern'])+r'(?:\s*=\s*|\s+)([^\s,;]+)'
        try:m=regex.search(pattern,text[:32000],regex.I,timeout=.025)
        except TimeoutError:raise ValueError('Extraction rule timed out: '+row['name'])
        if not m:continue
        value=row['value'] or (m.group(1) if m.groups() else m.group(0))
        value=re.sub(r'\$(\d+)',lambda x:m.group(int(x.group(1))) or '',value)
        kind=row['type']
        try:
            if kind=='ratio' or row['target']=='aspect_ratio':
                a,b=re.split(r'\s*[:xX/]\s*',value);a,b=int(a),int(b)
                if not 0<a<=65536 or not 0<b<=65536:raise ValueError('Ratio sides must be positive.')
                value=str(a)+':'+str(b)
            elif kind=='integer':value=int(value)
            elif kind=='number':value=float(value)
            elif kind=='boolean':
                if value.lower() not in {'true','false','1','0','on','off','yes','no'}:raise ValueError('Use true or false.')
                value=value.lower() in {'true','1','on','yes'}
        except (ValueError,TypeError) as e:raise ValueError('Invalid value for '+row['name']+': '+str(e)) from e
        params[row['target']]=value;matches.append({'rule':row['name'],'target':row['target'],'value':value})
        if row['remove']:text=(text[:m.start()]+' '+text[m.end():]).strip()
    return text,params,matches
