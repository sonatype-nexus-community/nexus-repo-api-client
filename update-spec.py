#
# Copyright 2019-Present Sonatype Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
import json
import os.path
import sys

import requests
from yaml import dump as yaml_dump

try:
    from yaml import CLoader as Loader, CDumper as Dumper
except ImportError:
    from yaml import Loader, Dumper

if len(sys.argv) != 2:
    print(f'Usage: {sys.argv[0]} <REPO_SERVER_URL>')
    sys.exit(0)

NXRM_SERVER_URL = sys.argv[1]
NXRM_SPEC_PATH = '/service/rest/swagger.json'


def parse_version_from_server_header(header: str) -> str:
    return header.split('/')[1].split(' ')[0]


def ensure_response(path: str, method: str, code: str, description: str) -> None:
    """NXRM has, on occasion, dropped a response entirely from the generated Swagger doc,
    or left the response in place but stripped its `content` (e.g. `{"description": "Success"}`
    with no schema). Recreate whichever part is missing (matching the last known-good spec)
    before patching its content. The skeleton includes an empty `application/json` schema so
    call sites that only patch a nested key (e.g. `...['content']['application/json']['schema']
    ['$ref'] = ...`) have something to patch."""
    responses = json_spec['paths'][path][method]['responses']
    existing = responses.get(code)
    if existing is None or 'content' not in existing:
        responses[code] = {
            'description': existing.get('description', description) if existing else description,
            'content': {
                'application/json': {
                    'schema': {}
                }
            }
        }


json_spec_response_v2 = requests.get(f'{NXRM_SERVER_URL}{NXRM_SPEC_PATH}')
NXRM_VERSION = parse_version_from_server_header(json_spec_response_v2.headers.get('Server', ''))
json_spec_v2 = json_spec_response_v2.json()

# We need to convert from Swagger 2.0 to OpenAPI 3
json_spec_response = requests.post('https://converter.swagger.io/api/convert', json=json_spec_v2)
json_spec = json_spec_response.json()

# Align OpenAPI Spec Version to 3.1.0
# json_spec['openapi'] = '3.1.0'

# Update OpenAPI Info Block
print('Updating `info`')
json_spec['info'] = {
    'title': 'Sonatype Nexus Repository Manager',
    # 'summary': 'Public REST API for Sonatype Nexus Repository',
    'description': 'This documents the available APIs into [Sonatype Nexus Repository Manager]'
                   '(https://www.sonatype.com/products/sonatype-nexus-repository) as of version ' + NXRM_VERSION + '.',
    'contact': {
        'name': 'Sonatype Community Maintainers',
        'url': 'https://github.com/sonatype-nexus-community'
    },
    'license': {
        'name': 'Apache-2.0',
        'url': 'http://www.apache.org/licenses/LICENSE-2.0.html'
    },
    'version': NXRM_VERSION
}

# Add `securitySchemes` under `components`
if 'components' in json_spec and 'securitySchemes' not in json_spec['components']:
    print('Adding `securitySchemes`...')
    json_spec['components']['securitySchemes'] = {
        'BasicAuth': {
            'type': 'http',
            'scheme': 'basic'
        }
    }
if 'security' not in json_spec:
    json_spec['security'] = [
        {
            'BasicAuth': []
        }
    ]

# Pin/Fix OperationID for GET /v1/repositories
print('Fixing and pinning OperationID for for GET /v1/repositories')
json_spec['paths']['/v1/repositories']['get']['operationId'] = 'getAllRepositories'

# Pin/Fix OperationIDs for all /v1/repositories/[FORMAT]/[TYPE]
print('Fixing and pinning OperationIDs for /v1/repositories/* paths...')
i = 0
for path in json_spec['paths']:
    if str(path).startswith('/v1/repositories/'):
        path_parts = str(path).split('/')
        if len(path_parts) > 4:
            format = path_parts[3]
            type = path_parts[4]
            for method in json_spec['paths'][path]:
                if str(method).lower() == 'get':
                    json_spec['paths'][path]['get'][
                        'operationId'] = f'get{format.capitalize()}{type.capitalize()}Repository'
                    i = i + 1
                if str(method).lower() == 'post':
                    json_spec['paths'][path]['post'][
                        'operationId'] = f'create{format.capitalize()}{type.capitalize()}Repository'
                    i = i + 1
                if str(method).lower() == 'put':
                    json_spec['paths'][path]['put'][
                        'operationId'] = f'update{format.capitalize()}{type.capitalize()}Repository'
                    i = i + 1
print(f'   Fixed {i} Repository Operations')

# Pin/Fix OperationIDs for all /v1/security/privileges/[TYPE]
print('Fixing and pinning OperationIDs for /v1/security/privileges/* paths...')
i = 0
for path in json_spec['paths']:
    if str(path).startswith('/v1/security/privileges/'):
        path_parts = str(path).split('/')
        if len(path_parts) > 4:
            t = path_parts[4]
            for method in json_spec['paths'][path]:
                if str(method).lower() == 'post':
                    json_spec['paths'][path]['post']['operationId'] = f'create{t.capitalize()}Privilege'
                    i = i + 1
                if str(method).lower() == 'put':
                    json_spec['paths'][path]['put']['operationId'] = f'update{t.capitalize()}Privilege'
                    i = i + 1
print(f'   Fixed {i} Privilege Operations')

print('Correcting Response Schema for GET Privileges Operations...')
with open(os.path.join(os.path.dirname(__file__), "snippets", "ApiPrivilegeRequest.json"), 'r') as o:
    json_spec['components']['schemas']['ApiPrivilegeRequest'] = json.load(o)

json_spec['paths']['/v1/security/privileges']['get']['operationId'] = 'getAllPrivileges'
ensure_response('/v1/security/privileges', 'get', '200', 'successful operation')
json_spec['paths']['/v1/security/privileges']['get']['responses']['200']['content'] = {
    'application/json': {
        'schema': {
            'type': 'array',
            'items': {
                '$ref': '#/components/schemas/ApiPrivilegeRequest'
            }
        }
    }
}
ensure_response('/v1/security/privileges/{privilegeName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/security/privileges/{privilegeName}']['get']['responses']['200']['content'] = {
    'application/json': {
        'schema': {
            '$ref': '#/components/schemas/ApiPrivilegeRequest'
        }
    }
}

print('     Done')

# Resolved in NXRM 3.86
# Fix Schemas relating to Repositories that are missing `format`, `type` and `url`
# repository_schemas_to_fix: list[dict[str, str]] = [
#     {'s': 'AptHostedApiRepository', 't': 'hosted', 'f': 'apt'},
#     {'s': 'AptProxyApiRepository', 't': 'proxy', 'f': 'apt'},
#     {'s': 'CargoGroupApiRepository', 't': 'group', 'f': 'cargo'},
#     {'s': 'CargoProxyApiRepository', 't': 'proxy', 'f': 'cargo'},
#     {'s': 'DockerGroupApiRepository', 't': 'group', 'f': 'docker'},
#     {'s': 'DockerHostedApiRepository', 't': 'hosted', 'f': 'docker'},
#     {'s': 'DockerProxyApiRepository', 't': 'proxy', 'f': 'docker'},
#     {'s': 'MavenHostedApiRepository', 't': 'hosted', 'f': 'maven2'},
#     {'s': 'MavenProxyApiRepository', 't': 'proxy', 'f': 'maven2'},
#     {'s': 'NugetProxyApiRepository', 't': 'proxy', 'f': 'nuget'},
#     {'s': 'SimpleApiGroupRepository', 't': 'group', 'f': None},
#     {'s': 'SimpleApiHostedRepository', 't': 'hosted', 'f': None},
#     {'s': 'NpmProxyApiRepository', 't': 'proxy', 'f': 'npm'},
#     {'s': 'SimpleApiGroupDeployRepository', 't': 'group', 'f': None},
#     {'s': 'SimpleApiProxyRepository', 't': 'proxy', 'f': None},
#     {'s': 'YumHostedApiRepository', 't': 'hosted', 'f': 'yum'}
# ]
# print('Fixing Repository Schemas...')
# for v in repository_schemas_to_fix:
#     json_spec['components']['schemas'][v['s']]['properties']['format'] = {
#         'type': 'string',
#     }
#     if v['f'] is not None:
#         json_spec['components']['schemas'][v['s']]['properties']['format']['default'] = v['f']
#     json_spec['components']['schemas'][v['s']]['properties']['type'] = {
#         'type': 'string',
#         'default': v['t']
#     }
#     json_spec['components']['schemas'][v['s']]['properties']['url'] = {
#         'type': 'string'
#     }
#     print(f'   Fixed `{v['s']}`')

# Fix Schema `StorageAttributes` - missing Write Policy
json_spec['components']['schemas']['StorageAttributes']['properties']['writePolicy'] = {
    'description': 'Controls if deployments of and updates to assets are allowed',
    'enum': ['allow', 'allow_once', 'deny'],
    'example': 'allow_once',
    'type': 'string'
}

# Update schema `HttpClientConnectionAuthenticationAttributes` to also include `preemptive`
json_spec['components']['schemas']['HttpClientConnectionAuthenticationAttributes']['properties']['preemptive'] = {
    'description': 'Whether to use pre-emptive authentication. Use with caution. Defaults to false.',
    'example': 'false',
    'type': 'boolean'
}

# Fix OperationID for some requests
operations_to_fix = [
    {'path': '/v1/blobstores/s3', 'method': 'post', 'operation_id': 'CreateS3BlobStore'},
    {'path': '/v1/blobstores/s3/{name}', 'method': 'get', 'operation_id': 'GetS3BlobStore'},
    {'path': '/v1/blobstores/s3/{name}', 'method': 'put', 'operation_id': 'UpdateS3BlobStore'},
    # `/v1/plan` and `/v1/plan/{planId}` reuse the same operationId for delete/put - disambiguate
    # the bulk (no id) operations, matching their "all"/"execute" semantics from `summary`.
    {'path': '/v1/plan', 'method': 'delete', 'operation_id': 'deleteAllPlans'},
    {'path': '/v1/plan', 'method': 'put', 'operation_id': 'executeAllPlans'},
    {'path': '/v1/plan/{planId}', 'method': 'put', 'operation_id': 'executePlan'},
    # `GET /v2/security/saml/users` was introduced reusing the `listSecuritySamlUsers`
    # operationId from `GET /v1/security/saml/users` - disambiguate by version.
    {'path': '/v2/security/saml/users', 'method': 'get', 'operation_id': 'listSecuritySamlUsersV2'},
    # `PUT` and `PATCH /v1/evaluation/settings-with-repos` share the `updateEvaluationSettingsWithRepos`
    # operationId - disambiguate the partial update (PATCH).
    {'path': '/v1/evaluation/settings-with-repos', 'method': 'patch', 'operation_id': 'patchEvaluationSettingsWithRepos'},
    # `GET /v1/trash/{entityType}` and `GET /v1/trash/{entityType}/{identifier}` share the `getTrash`
    # operationId - disambiguate the list operation.
    {'path': '/v1/trash/{entityType}', 'method': 'get', 'operation_id': 'listTrashByEntityType'},
]
i = 0
print('Overriding operation IDs...')
for o in operations_to_fix:
    print(f'    Setting OperationID to {o['operation_id']} for {o['method']}:{o['path']}')
    json_spec['paths'][o['path']][o['method']]['operationId'] = o['operation_id']
    i = i + 1
print(f'Overwrote {i} Operation IDs')

# Add Response Schema /system/ldap/* PATHS
print('Fixing /security/ldap/* response schemas...')
ensure_response('/v1/security/ldap', 'get', '200', 'LDAP server list returned')
json_spec['paths']['/v1/security/ldap']['get']['responses']['200']['content'] = {
    'application/json': {
        'schema': {
            'type': 'array',
            'items': {
                '$ref': '#/components/schemas/ReadLdapServerXo'
            }
        }
    }
}
ensure_response('/v1/security/ldap/{name}', 'get', '200', 'LDAP server returned')
json_spec['paths']['/v1/security/ldap/{name}']['get']['responses']['200']['content'] = {
    'application/json': {
        'schema': {
            '$ref': '#/components/schemas/ReadLdapServerXo'
        }
    }
}
print('Fixing Create/Update Schema required objects for /security/ldap/*')
temp_required: list[str] = json_spec['components']['schemas']['CreateLdapServerXo']['required']
# temp_required.remove('groupType') Removed for 3.90.1
json_spec['components']['schemas']['CreateLdapServerXo']['required'] = temp_required
json_spec['components']['schemas']['ReadLdapServerXo']['required'] = temp_required
json_spec['components']['schemas']['UpdateLdapServerXo']['required'] = temp_required
print('Done')

# Not required from NXRM 3.85.0 onwards
# print('Fixing response schema for IQ Connection...')
# json_spec['paths']['/v1/iq']['get']['responses']['200']['content'] = {
#     'application/json': {
#         'schema': {
#             '$ref': '#/components/schemas/IqConnectionXo'
#         }
#     }
# }
# print('     Done')

print('Adding missing 201 empty responses...')
paths_missing_201: dict[str, list[str]] = {
    '/v1/security/privileges/application': ['post'],
    '/v1/security/privileges/repository-admin': ['post'],
    '/v1/security/privileges/repository-content-selector': ['post'],
    '/v1/security/privileges/repository-view': ['post'],
    '/v1/security/privileges/script': ['post'],
    '/v1/security/privileges/wildcard': ['post'],
}
for p, ms in paths_missing_201.items():
    for m in ms:
        json_spec['paths'][p][m]['responses'].update({'201': {'content': {}, 'description': 'Success'}})
print('     Done')

print('Adding missing 204 empty responses...')
paths_missing_204: dict[str, list[str]] = {
    '/v1/security/privileges/application/{privilegeName}': ['put'],
    '/v1/security/privileges/repository-admin/{privilegeName}': ['put'],
    '/v1/security/privileges/repository-content-selector/{privilegeName}': ['put'],
    '/v1/security/privileges/repository-view/{privilegeName}': ['put'],
    '/v1/security/privileges/script/{privilegeName}': ['put'],
    '/v1/security/privileges/wildcard/{privilegeName}': ['put'],
    '/v1/security/roles/{id}': ['delete'],
    '/v1/security/users/{userId}': ['put'],
    '/v1/security/users/{userId}/change-password': ['put']
}
for p, ms in paths_missing_204.items():
    for m in ms:
        json_spec['paths'][p][m]['responses'].update({'204': {'content': {}, 'description': 'Success'}})
print('     Done')

print('Correcting schema InputStream...')
json_spec['components']['schemas']['InputStream'] = {
    'type': 'string',
    'format': 'binary'
}
print('     Done')

print('Correcting response schema for GET /v1/repositories/docker/hosted/{name}...')
json_spec['components']['schemas']['DockerHostedApiRepository']['properties']['storage'] = {
    '$ref': '#/components/schemas/DockerHostedStorageAttributes'
}
print('     Done')

print('Correcting response schema for GET /v1/repositories/pypi/proxy/{name}...')
json_spec['components']['schemas'].update({
    'PyPiProxyApiRepository': {
        'properties': {
            'cleanup': {'$ref': '#/components/schemas/CleanupPolicyAttributes'},
            'firewall': {'$ref': '#/components/schemas/FirewallAttributes'},
            'format': {'type': 'string', 'default': 'pypi'},
            'httpClient': {'$ref': '#/components/schemas/HttpClientAttributes'},
            'name': {
                'description': 'A unique identifier for this repository',
                'pattern': '^[a-zA-Z0-9\\-]{1}[a-zA-Z0-9_\\-\\.]*$',
                'type': 'string',
            },
            'negativeCache': {'$ref': '#/components/schemas/NegativeCacheAttributes'},
            'online': {
                'description': 'Whether this repository accepts incoming requests',
                'type': 'boolean',
            },
            'proxy': {'$ref': '#/components/schemas/ProxyAttributes'},
            'pypi': {'$ref': '#/components/schemas/PyPiProxyAttributes'},
            'replication': {'$ref': '#/components/schemas/ReplicationAttributes'},
            'routingRuleName': {'type': 'string'},
            'storage': {'$ref': '#/components/schemas/StorageAttributes'},
            'type': {'type': 'string', 'default': 'proxy'},
            'url': {'type': 'string'},
        },
        'required': [
            'format', 'httpClient', 'name', 'negativeCache', 'online', 'proxy', 'pypi', 'storage', 'type', 'url'
        ]
    }
})
ensure_response('/v1/repositories/pypi/proxy/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/pypi/proxy/{repositoryName}']['get']['responses']['200']['content'][('application'
                                                                                                          '/json')][
    'schema']['$ref'] = '#/components/schemas/PyPiProxyApiRepository'
print('     Done')

print('Correcting response schema for GET /v1/repositories/{format}/{group}/{name} where writable member...')
paths_to_fix_writable_member = [
    '/v1/repositories/pypi/group/{repositoryName}'
]
for p in paths_to_fix_writable_member:
    ensure_response(p, 'get', '200', 'successful operation')
    json_spec['paths'][p]['get']['responses']['200']['content']['application/json']['schema'] = {
        '$ref': '#/components/schemas/SimpleApiGroupDeployRepository'
    }
# Resolved in NXRM 3.85
# json_spec['components']['schemas']['PypiGroupRepositoryApiRequest']['properties']['group'] = {
#     '$ref': '#/components/schemas/GroupDeployAttributes'
# }
print('     Done')

print('Correcting response schema for GET /v1/repositories/raw/*/{name}...')
json_spec['components']['schemas'].update({
    'RawGroupApiRepository': {
        'properties': {
            'format': {'type': 'string', 'default': 'raw'},
            'group': {'$ref': '#/components/schemas/GroupAttributes'},
            'name': {
                'description': 'A unique identifier for this repository',
                'pattern': '^[a-zA-Z0-9\\-]{1}[a-zA-Z0-9_\\-\\.]*$',
                'type': 'string',
            },
            'online': {
                'description': 'Whether this repository accepts incoming requests',
                'type': 'boolean',
            },
            'raw': {'$ref': '#/components/schemas/RawAttributes'},
            'storage': {'$ref': '#/components/schemas/StorageAttributes'},
            'type': {'type': 'string', 'default': 'group'},
            'url': {'type': 'string'},
        },
        'required': [
            'format', 'group', 'name', 'online', 'raw', 'storage', 'type', 'url'
        ]
    }
})
ensure_response('/v1/repositories/raw/group/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/raw/group/{repositoryName}']['get']['responses']['200']['content'][('application'
                                                                                                         '/json')][
    'schema']['$ref'] = '#/components/schemas/RawGroupApiRepository'
json_spec['components']['schemas'].update({
    'RawHostedApiRepository': {
        'properties': {
            'cleanup': {'$ref': '#/components/schemas/CleanupPolicyAttributes'},
            'component': {'$ref': '#/components/schemas/ComponentAttributes'},
            'format': {'type': 'string', 'default': 'raw'},
            'name': {
                'description': 'A unique identifier for this repository',
                'pattern': '^[a-zA-Z0-9\\-]{1}[a-zA-Z0-9_\\-\\.]*$',
                'type': 'string',
            },
            'online': {
                'description': 'Whether this repository accepts incoming requests',
                'type': 'boolean',
            },
            'raw': {'$ref': '#/components/schemas/RawAttributes'},
            'storage': {'$ref': '#/components/schemas/HostedStorageAttributes'},
            'type': {'type': 'string', 'default': 'hosted'},
            'url': {'type': 'string'},
        },
        'required': [
            'format', 'name', 'online', 'raw', 'storage', 'type', 'url'
        ]
    }
})
ensure_response('/v1/repositories/raw/hosted/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/raw/hosted/{repositoryName}']['get']['responses']['200']['content'][('application'
                                                                                                          '/json')][
    'schema']['$ref'] = '#/components/schemas/RawHostedApiRepository'
json_spec['components']['schemas'].update({
    'RawProxyApiRepository': {
        'properties': {
            'cleanup': {'$ref': '#/components/schemas/CleanupPolicyAttributes'},
            'firewall': {'$ref': '#/components/schemas/FirewallAttributes'},
            'format': {'type': 'string', 'default': 'raw'},
            'httpClient': {'$ref': '#/components/schemas/HttpClientAttributes'},
            'name': {
                'description': 'A unique identifier for this repository',
                'pattern': '^[a-zA-Z0-9\\-]{1}[a-zA-Z0-9_\\-\\.]*$',
                'type': 'string',
            },
            'negativeCache': {'$ref': '#/components/schemas/NegativeCacheAttributes'},
            'online': {
                'description': 'Whether this repository accepts incoming requests',
                'type': 'boolean',
            },
            'proxy': {'$ref': '#/components/schemas/ProxyAttributes'},
            'raw': {'$ref': '#/components/schemas/RawAttributes'},
            'replication': {'$ref': '#/components/schemas/ReplicationAttributes'},
            'routingRuleName': {'type': 'string'},
            'storage': {'$ref': '#/components/schemas/StorageAttributes'},
            'type': {'type': 'string', 'default': 'raw'},
            'url': {'type': 'string'},
        },
        'required': [
            'format', 'httpClient', 'name', 'negativeCache', 'online', 'proxy', 'raw', 'storage', 'type', 'url'
        ]
    }
})
ensure_response('/v1/repositories/raw/proxy/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/raw/proxy/{repositoryName}']['get']['responses']['200']['content'][('application'
                                                                                                         '/json')][
    'schema']['$ref'] = '#/components/schemas/RawProxyApiRepository'
print('     Done')

print('Correcting Schema CargoGroupApiRepository...')
json_spec['components']['schemas']['CargoGroupApiRepository']['properties']['group'] = {
    '$ref': '#/components/schemas/GroupAttributes'
}
print('     Done')

print('Correcting response schema for GET /v1/repositories/conan/group/{repositoryName}...')
ensure_response('/v1/repositories/conan/group/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/conan/group/{repositoryName}']['get']['responses']['200']['content'][('application'
                                                                                                           '/json')][
    'schema']['$ref'] = '#/components/schemas/SimpleApiGroupDeployRepository'
print('     Done')

print('Correcting requestBody schema for POST /v1/system/license...')
# NXRM declares the `application/octet-stream` body as `type: object`, which generators map to a map/dict type
# that cannot be serialised as a binary payload (e.g. Go: "invalid body type application/octet-stream").
json_spec['paths']['/v1/system/license']['post']['requestBody']['content']['application/octet-stream']['schema'] = {
    'type': 'string',
    'format': 'binary'
}
print('     Done')

print('Injecting requestBody schema for PUT /v1/tasks/{taskId}...')
json_spec['paths']['/v1/tasks/{taskId}']['put']['requestBody']['content']['application/json']['schema'] = {
    'properties': {
        'alertEmail': {
            'description': 'e-mail for task notifications.',
            'type': 'string'
        },
        'enabled': {
            'description': 'Indicates if the task would be enabled.',
            'type': 'boolean'
        },
        'frequency': {
            '$ref': '#/components/schemas/FrequencyXO'
        },
        'name': {
            'description': 'The name of the task template.',
            'type': 'string'
        },
        'notificationCondition': {
            'description': 'Condition required to notify a task execution.',
            'enum': ['FAILURE', 'SUCCESS_FAILURE'],
            'type': 'string'
        },
        'properties': {
            'additionalProperties': {
                'type': 'string'
            },
            'description': 'Additional properties for the task',
            'type': 'object'
        },
        'type': {
            'description': 'The type of task to be created.',
            'type': 'string'
        }
    },
    'required': [
        'enabled', 'frequency', 'name', 'notificationCondition'
    ]
}
print('     Done')

print('Injecting Response Schema for POST /v1/tasks...')
json_spec['paths']['/v1/tasks']['post']['responses'] = {
    '201': {
        'content': {
            'application/json': {
                'schema': {
                    'properties': {
                        'id': {
                            'description': 'Task ID',
                            'format': 'uuid',
                            'type': 'string'
                        }
                    },
                    'required': ['id']
                }
            }
        },
        'description': 'Task created successfully'
    }
}
print('     Done')

print('Adding missing `tags` field for schema `ComponentXO`...')
json_spec['components']['schemas']['ComponentXO']['properties']['tags'] = {
    'items': {
        'type': 'string'
    },
    'type': 'array'
}
print('     Done')

print('Correct `attributes` field for schema `TagXO`...')
json_spec['components']['schemas']['TagXO']['properties']['attributes'] = {
    'additionalProperties': {},
    'type': 'object'
}
print('     Done')

print('Correct response schema for `GET /v1/repositories/conan/proxy/{repositoryName}`...')
json_spec['components']['schemas'].update({
    'ConanProxyApiRepository': {
        'allOf': [
            {
                '$ref': '#/components/schemas/ConanProxyRepositoryApiRequest'
            },
            {
                'type': 'object',
                'required': ['format', 'type', 'url'],
                'properties': {
                    'format': {'type': 'string', 'default': 'conan'},
                    'type': {'type': 'string', 'default': 'proxy'},
                    'url': {'type': 'string'},
                    'routingRuleName': {
                        'description': 'The name of the routing rule assigned to this repository',
                        'type': 'string'
                    }
                }
            }
        ]
    }
})
ensure_response('/v1/repositories/conan/proxy/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/conan/proxy/{repositoryName}']['get']['responses']['200']['content'][
    'application/json']['schema'] = {
    '$ref': '#/components/schemas/ConanProxyApiRepository'
}
print('     Done')

print('Patching schema `HttpSettingsXo`...')
json_spec['components']['schemas']['HttpSettingsXo']['properties']['nonProxyHosts'].update({'nullable': 'true'})
json_spec['components']['schemas']['HttpSettingsXo']['properties']['userAgent'].update({'nullable': 'true'})
json_spec['components']['schemas']['ProxySettingsXo'].update({'nullable': 'true'})
print('     Done')

print('Inject response schema for POST /v1/iq/verify-connection and set OperationId')
json_spec['paths']['/v1/iq/verify-connection']['post']['operationId'] = 'verifyIqConnection'
ensure_response('/v1/iq/verify-connection', 'post', '200',
                 'Connection verification complete, check response body for result')
json_spec['paths']['/v1/iq/verify-connection']['post']['responses']['200']['content'] = {
    'application/json': {
        'schema': {
            '$ref': '#/components/schemas/IqConnectionVerificationXo'
        }
    }
}
print('     Done')

print('Inject response schema for GET /v1/repositories/terraform/proxy/{repositoryName}')
ensure_response('/v1/repositories/terraform/proxy/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/terraform/proxy/{repositoryName}']['get']['responses']['200']['content'] = {
    'application/json': {
        'schema': {
            '$ref': '#/components/schemas/TerraformProxyApiRepository'
        }
    }
}
print('     Done')

print('Complete type for `terraform.uploadType` for POST /v1/components')
# NXRM has, on occasion, dropped the entire multipart `requestBody` for this operation from the
# generated Swagger doc. Re-create it (as seen in NXRM 3.93) before patching `terraform.uploadType`.
if 'requestBody' not in json_spec['paths']['/v1/components']['post']:
    with open(os.path.join(os.path.dirname(__file__), "snippets", "ComponentsUploadRequestBody.json"), 'r') as o:
        json_spec['paths']['/v1/components']['post']['requestBody'] = json.load(o)
json_spec['paths']['/v1/components']['post']['requestBody']['content']['multipart/form-data']['schema']['properties'][
    'terraform.uploadType'] = {
    'description': 'terraform Upload Type',
    'enum': ['module', 'provider'],
    'type': 'string'
}
print('     Done')

print('Correct response schema for POST /v1/tasks')
json_spec['paths']['/v1/tasks']['post']['responses']['201']['content']['application/json'] = {
    'schema': {
        '$ref': '#/components/schemas/TaskXO'
    }
}
print('     Done')

print('Fix `TerraformHostedRepositoryApiRequest` schema (missing fields)')
json_spec['components']['schemas']['TerraformHostedRepositoryApiRequest']['properties'].update({
    'format': {
        'type': 'string',
        'default': 'terraform'
    },
    'type': {
        'type': 'string',
        'default': 'hosted'
    },
    'url': {
        'type': 'string'
    },
    'component': {
        '$ref': '#/components/schemas/ComponentAttributes'
    }
})
print('     Done')

print('Correct response schema for GET /v1/repositories/terraform/hosted/{repositoryName')
ensure_response('/v1/repositories/terraform/hosted/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/terraform/hosted/{repositoryName}']['get']['responses']['200']['content'][
    'application/json'] = {
    'schema': {
        '$ref': '#/components/schemas/TerraformHostedRepositoryApiRequest'
    }
}
print('     Done')

print('Correct response schema for GET /v1/repositories/swift/proxy/{repositoryName}')
ensure_response('/v1/repositories/swift/proxy/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/swift/proxy/{repositoryName}']['get']['responses']['200']['content'][
    'application/json'] = {
    'schema': {
        '$ref': '#/components/schemas/SwiftProxyApiRepository'
    }
}
print('     Done')

# Updates for NXRM 3.92.x
print('Correct invalid schema name "Licensed Solution"...')
if 'Licensed Solution' in json_spec['components']['schemas']:
    json_spec['components']['schemas']['LicensedSolution'] = json_spec['components']['schemas']['Licensed Solution']
    del json_spec['components']['schemas']['Licensed Solution']
    # Only repoint the ref when we actually performed the rename above - otherwise NXRM is already
    # emitting a validly-named schema (e.g. `LicensedSolutionXO`) and the existing $ref is correct;
    # forcibly overwriting it here would point at a component that no longer exists.
    json_spec['components']['schemas']['IqConnectionXo']['properties']['licensedSolutions']['items'][
        '$ref'] = '#/components/schemas/LicensedSolution'
    print('     Done')
else:
    # Resolved upstream - NXRM no longer emits the schema under the invalid, space-containing name.
    print('     Skipped - schema name already correct')

# Patch TerraformProxyApiRepository schema - now missing `terraform` item
json_spec['components']['schemas']['TerraformProxyApiRepository']['properties']['terraform'] = {
    '$ref': '#/components/schemas/TerraformAttributes'
}

print('Correct response schema for GET /v1/repositories/yum/proxy/{repositoryName}...')
json_spec['components']['schemas'].update({
    'YumProxyApiRepository': {
        'allOf': [
            {
                '$ref': '#/components/schemas/YumProxyRepositoryApiRequest'
            },
            {
                'type': 'object',
                'required': ['format', 'type', 'url'],
                'properties': {
                    'format': {'type': 'string', 'default': 'yum'},
                    'type': {'type': 'string', 'default': 'proxy'},
                    'url': {'type': 'string'},
                    'routingRuleName': {
                        'description': 'The name of the routing rule assigned to this repository',
                        'type': 'string'
                    }
                }
            }
        ]
    }
})
ensure_response('/v1/repositories/yum/proxy/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/yum/proxy/{repositoryName}']['get']['responses']['200']['content'][
    'application/json']['schema'] = {
    '$ref': '#/components/schemas/YumProxyApiRepository'
}
print('     Done')

print('Correct response schema for GET /v1/repositories/yum/group/{repositoryName}...')
json_spec['components']['schemas'].update({
    'YumGroupApiRepository': {
        'allOf': [
            {
                '$ref': '#/components/schemas/YumGroupRepositoryApiRequest'
            },
            {
                'type': 'object',
                'required': ['format', 'type', 'url'],
                'properties': {
                    'format': {'type': 'string', 'default': 'yum'},
                    'type': {'type': 'string', 'default': 'group'},
                    'url': {'type': 'string'}
                }
            }
        ]
    }
})
ensure_response('/v1/repositories/yum/group/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/yum/group/{repositoryName}']['get']['responses']['200']['content'][
    'application/json']['schema'] = {
    '$ref': '#/components/schemas/YumGroupApiRepository'
}
print('     Done')

print('Correct response schema for GET /v1/repositories/alpine/hosted/{repositoryName}...')
json_spec['components']['schemas'].update({
    'AlpineHostedApiRepository': {
        'allOf': [
            {
                '$ref': '#/components/schemas/AlpineHostedRepositoryApiRequest'
            },
            {
                'type': 'object',
                'required': ['format', 'type', 'url'],
                'properties': {
                    'format': {'type': 'string', 'default': 'alpine'},
                    'type': {'type': 'string', 'default': 'hosted'},
                    'url': {'type': 'string'},
                }
            }
        ]
    }
})
ensure_response('/v1/repositories/alpine/hosted/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/alpine/hosted/{repositoryName}']['get']['responses']['200']['content'][
    'application/json']['schema'] = {
    '$ref': '#/components/schemas/AlpineHostedApiRepository'
}
print('     Done')

print('Correct response schema for GET /v1/repositories/alpine/proxy/{repositoryName}...')
json_spec['components']['schemas'].update({
    'AlpineProxyApiRepository': {
        'allOf': [
            {
                '$ref': '#/components/schemas/AlpineProxyRepositoryApiRequest'
            },
            {
                'type': 'object',
                'required': ['format', 'type', 'url'],
                'properties': {
                    'format': {'type': 'string', 'default': 'alpine'},
                    'type': {'type': 'string', 'default': 'proxy'},
                    'url': {'type': 'string'},
                    'routingRuleName': {
                        'description': 'The name of the routing rule assigned to this repository',
                        'type': 'string'
                    }
                }
            }
        ]
    }
})
ensure_response('/v1/repositories/alpine/proxy/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/alpine/proxy/{repositoryName}']['get']['responses']['200']['content'][
    'application/json']['schema'] = {
    '$ref': '#/components/schemas/AlpineProxyApiRepository'
}
print('     Done')

print('Correct response schema for GET /v1/repositories/alpine/group/{repositoryName}...')
json_spec['components']['schemas'].update({
    'AlpineGroupApiRepository': {
        'allOf': [
            {
                '$ref': '#/components/schemas/AlpineGroupRepositoryApiRequest'
            },
            {
                'type': 'object',
                'required': ['format', 'type', 'url'],
                'properties': {
                    'format': {'type': 'string', 'default': 'alpine'},
                    'type': {'type': 'string', 'default': 'group'},
                    'url': {'type': 'string'},
                }
            }
        ]
    }
})
ensure_response('/v1/repositories/alpine/group/{repositoryName}', 'get', '200', 'successful operation')
json_spec['paths']['/v1/repositories/alpine/group/{repositoryName}']['get']['responses']['200']['content'][
    'application/json']['schema'] = {
    '$ref': '#/components/schemas/AlpineGroupApiRepository'
}
print('     Done')

print('Fix `SwiftHostedRepositoryApiRequest` schema (missing `component`)')
json_spec['components']['schemas']['SwiftHostedRepositoryApiRequest']['properties']['component'] = {
    '$ref': '#/components/schemas/ComponentAttributes'
}
print('     Done')

# Remaining GET /v1/repositories/{format}/{hosted|proxy|group}/{repositoryName} paths whose response
# schema still resolves to the generic, 5-field `AbstractApiRepository` instead of the rich, real
# response NXRM actually sends (see the Alpine/Yum/Conan/Raw patches above for the same fix applied
# by hand). Every one of these formats already has a `{base}{Type}RepositoryApiRequest` schema that
# matches the real response shape except for `format`/`type`/`url`, so compose it via `allOf` rather
# than redeclaring every property.
print('Correcting response schema for remaining GET /v1/repositories/{format}/{type}/{repositoryName}...')
repository_get_paths_to_fix = [
    ('apt', 'hosted', 'Apt'),
    ('apt', 'proxy', 'Apt'),
    ('cargo', 'hosted', 'Cargo'),
    ('cocoapods', 'proxy', 'Cocoapods'),
    ('composer', 'group', 'Composer'),
    ('composer', 'hosted', 'Composer'),
    ('composer', 'proxy', 'Composer'),
    ('conan', 'hosted', 'Conan'),
    ('conda', 'hosted', 'Conda'),
    ('conda', 'proxy', 'Conda'),
    ('gitlfs', 'hosted', 'GitLfs'),
    ('go', 'group', 'Golang'),
    ('go', 'hosted', 'Golang'),
    ('go', 'proxy', 'Golang'),
    ('helm', 'hosted', 'Helm'),
    ('helm', 'proxy', 'Helm'),
    ('huggingface', 'proxy', 'HuggingFace'),
    ('maven', 'group', 'Maven'),
    ('maven', 'hosted', 'Maven'),
    ('maven', 'proxy', 'Maven'),
    ('npm', 'hosted', 'Npm'),
    ('nuget', 'group', 'Nuget'),
    ('nuget', 'hosted', 'Nuget'),
    ('oci', 'group', 'Oci'),
    ('oci', 'hosted', 'Oci'),
    ('oci', 'proxy', 'Oci'),
    ('p2', 'proxy', 'P2'),
    ('pub', 'group', 'Pub'),
    ('pub', 'hosted', 'Pub'),
    ('pub', 'proxy', 'Pub'),
    ('pypi', 'hosted', 'Pypi'),
    ('r', 'group', 'R'),
    ('r', 'hosted', 'R'),
    ('r', 'proxy', 'R'),
    ('rubygems', 'group', 'RubyGems'),
    ('rubygems', 'hosted', 'RubyGems'),
    ('rubygems', 'proxy', 'RubyGems'),
    ('swift', 'hosted', 'Swift'),
]
for fmt, typ, base in repository_get_paths_to_fix:
    request_schema = f'{base}{typ.capitalize()}RepositoryApiRequest'
    response_schema = f'{base}{typ.capitalize()}ApiRepository'
    json_spec['components']['schemas'][response_schema] = {
        'allOf': [
            {
                '$ref': f'#/components/schemas/{request_schema}'
            },
            {
                'type': 'object',
                'required': ['format', 'type', 'url'],
                'properties': {
                    'format': {'type': 'string', 'default': fmt},
                    'type': {'type': 'string', 'default': typ},
                    'url': {'type': 'string'}
                }
            }
        ]
    }
    path = f'/v1/repositories/{fmt}/{typ}/{{repositoryName}}'
    ensure_response(path, 'get', '200', 'successful operation')
    json_spec['paths'][path]['get']['responses']['200']['content']['application/json']['schema'] = {
        '$ref': f'#/components/schemas/{response_schema}'
    }
print(f'   Fixed {len(repository_get_paths_to_fix)} Repository GET response schemas')

print('Correcting response schema for GET /v1/cleanup-policies...')
ensure_response('/v1/cleanup-policies', 'get', '200', 'The list of existing policies')
json_spec['paths']['/v1/cleanup-policies']['get']['responses']['200']['content'] = {
    'application/json': {
        'schema': {
            'type': 'array',
            'items': {
                '$ref': '#/components/schemas/CleanupPolicyResourceXO'
            }
        }
    }
}
print('     Done')

print('Correcting response schema for GET /v1/cleanup-policies/{name}...')
ensure_response('/v1/cleanup-policies/{name}', 'get', '200', 'Policy if exists')
json_spec['paths']['/v1/cleanup-policies/{name}']['get']['responses']['200']['content'] = {
    'application/json': {
        'schema': {
            '$ref': '#/components/schemas/CleanupPolicyResourceXO'
        }
    }
}
print('     Done')

# NXRM's own Swagger doc declares these list operations as returning the generic, untyped `Page`
# schema (`items: object`) even though the response body is actually a page of a specific XO type -
# NXRM already defines the matching typed `Page*XO` schema (proven by `search`/`search/assets`,
# which reuse the very same typed schemas), it just isn't wired up to these operations. Point each
# at its typed schema so the generated Go/Java/Python/TS clients return real structs instead of
# maps, matching the actual response shape.
print('Correcting response schema for GET operations mistakenly typed as generic `Page`...')
page_operations_to_type: dict[str, str] = {
    '/v1/components': 'PageComponentXO',
    '/v1/assets': 'PageAssetXO',
    '/v1/configuration/assets': 'PageAssetXO',
    '/v1/plan': 'PageReconcilePlanXO',
    '/v1/plan/details': 'PageReconcilePlanDetailsXO',
}
for p, typed_schema in page_operations_to_type.items():
    json_spec['paths'][p]['get']['responses']['200']['content']['application/json']['schema'] = {
        '$ref': f'#/components/schemas/{typed_schema}'
    }
    print(f'    Set {p} to `{typed_schema}`')
print('     Done')

# NXRM has, on occasion, dropped `description` from the `200` response of repository-format GET
# endpoints across many/all formats (not just the ones patched by name above). OpenAPI Generator
# requires it, so backfill it wherever it's missing rather than special-casing every format.
print('Backfilling missing `200` response descriptions for /v1/repositories/* GET endpoints...')
i = 0
for path in json_spec['paths']:
    if str(path).startswith('/v1/repositories/'):
        get_op = json_spec['paths'][path].get('get')
        if get_op and '200' in get_op.get('responses', {}) and 'description' not in get_op['responses']['200']:
            get_op['responses']['200']['description'] = 'successful operation'
            i = i + 1
print(f'   Fixed {i} missing response descriptions')


with open('./spec/openapi.yaml', 'w') as output_yaml_specfile:
    output_yaml_specfile.write(yaml_dump(json_spec))
