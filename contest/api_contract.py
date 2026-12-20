"""Wire keys shared by the exported server and the OpenAPI description."""
INPUTS = {
    'register':('username password',''), 'login':('username password',''),
    'logout':('',''), 'meta':('',''),
    'query':('entity','search filters related sort descending offset limit'),
    'create':('entity id data request_id','links'),
    'edit':('entity id data version request_id',''),
    'change':('entity id event version request_id','')
}


def openapi(design):
    string = {'type':'string'}
    integer = {'type':'integer'}
    args = dict(version=integer, offset=integer, limit=integer, descending={'type':'boolean'},
                entity=dict(type='string',enum=[e['name'] for e in design['entities']]),
                password=dict(type='string',format='password',writeOnly=True,minLength=12,maxLength=128),
                **{k:{'type':'object'} for k in ('data','links','filters','related')})
    paths = {}
    schemas = {}
    outputs = dict(register='id',login='token',logout='ok',meta='role entities',query='items total offset')
    types = dict(version=integer,offset=integer,total=integer,ok={'type':'boolean'},
                 items={'type':'array','items':{'type':'object'}},entities={'type':'array','items':{'type':'object'}})
    def obj(keys, fields):
        return dict(type='object',required=keys,properties={k:fields.get(k,string) for k in keys},
                    additionalProperties=False)
    def content(schema):
        return {'application/json':{'schema':schema}}

    for i,e in enumerate(design['entities']):
        columns = {}
        for f in e['fields']:
            item = {'type':{'text':'string','date':'string','enum':'string'}.get(f['type'],f['type'])}
            if f['choices']:
                item['enum'] = f['choices']
            if f['type']=='date':
                item['format'] = 'date'
            if 'default' in f:
                item['default'] = f['default']
            item.update(title=f['label'],writeOnly=f['private'])
            columns[f['name']] = item
        schemas['Entity'+str(i)] = dict(title=e['name'],type='object',properties=columns,additionalProperties=False)
    for op,(required,optional) in INPUTS.items():
        body = obj((required+' '+optional).split(),args)
        body['required'] = required.split()
        status = '201' if op in ('create','register') else '200'
        result = obj(outputs.get(op,'id state version').split(),types)
        if op in ('create','edit'):
            body['oneOf'] = [{'properties':{'entity':{'const':e['name']},
                                          'data':{'$ref':'#/components/schemas/Entity'+str(i)}}}
                             for i,e in enumerate(design['entities'])]
        paths['/api/'+op] = {'post':dict(operationId=op,
            security=[] if op in ('register','login') else [{'session':[]}],
            requestBody=dict(required=True,content=content(body)),
            responses={status:dict(description='成功',content=content(result)),
                       'default':dict(description='错误',content=content(obj(['code','error'],{})))})}
    return dict(openapi='3.1.0',info=dict(title='赛途业务组件',version='2'),paths=paths,
                components=dict(schemas=schemas,securitySchemes={'session':{'type':'http','scheme':'bearer'}}))
