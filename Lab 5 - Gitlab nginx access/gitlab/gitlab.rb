external_url 'https://gitlab.localhost'

nginx['listen_port'] = 8929
nginx['listen_https'] = false
nginx['redirect_http_to_https'] = false
nginx['proxy_set_headers'] = {
  "X-Forwarded-Proto" => "https",
  "X-Forwarded-Ssl" => "on"
}

gitlab_rails['gitlab_shell_ssh_port'] = 2224

registry_external_url 'https://gitlab.localhost:5050'
registry['registry_http_addr'] = '0.0.0.0:5000'
registry_nginx['enable'] = false

puma['worker_processes'] = 0
sidekiq['concurrency'] = 5
prometheus_monitoring['enable'] = false

gitlab_rails['omniauth_enabled'] = true
gitlab_rails['omniauth_allow_single_sign_on'] = ['openid_connect']
gitlab_rails['omniauth_block_auto_created_users'] = false
gitlab_rails['omniauth_auto_link_user'] = ['openid_connect']

gitlab_rails['omniauth_providers'] = [
  {
    name: 'openid_connect',
    label: 'Keycloak',
    args: {
      name: 'openid_connect',
      scope: ['openid', 'profile', 'email'],
      issuer: 'http://keycloak.localhost:8080/realms/ict-lab',
      discovery: false,
      client_auth_method: 'basic',
      uid_field: 'preferred_username',
      client_options: {
        identifier: 'gitlab',
        secret: 'gitlab-client-secret',
        redirect_uri: 'https://gitlab.localhost/users/auth/openid_connect/callback',
        authorization_endpoint: 'http://keycloak.localhost:8080/realms/ict-lab/protocol/openid-connect/auth',
        token_endpoint: 'http://keycloak:8080/realms/ict-lab/protocol/openid-connect/token',
        userinfo_endpoint: 'http://keycloak:8080/realms/ict-lab/protocol/openid-connect/userinfo',
        jwks_uri: 'http://keycloak:8080/realms/ict-lab/protocol/openid-connect/certs'
      }
    }
  }
]
