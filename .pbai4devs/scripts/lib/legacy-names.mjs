// Names AgentDevKit used before 0.1.0 and the ones that replaced them. Data only: installations made
// by earlier versions keep the earlier names until an upgrade maps them.

// The last release that installed the earlier names.
export const lastEarlierRelease = '0.0.45';

// Front matter and title of the whole entry files that releases before 0.0.5 wrote around the managed block.
export const legacyEntrypointHeads = {
  'AGENTS.md': '---\ndescription: Funcionamento e descoberta dos recursos compartilhados dos agentes.\n---\n\n# Instruções para agentes',
  'CLAUDE.md': '---\ndescription: "Instruções do projeto para Claude."\n---\n\n# Instruções para Claude',
  'GEMINI.md': '---\ndescription: Instruções compartilhadas para Gemini.\n---\n\n# Instruções para Gemini',
};

// Resource names by kind. A skill lives in skills/<category>/<name>, and either part may have changed.
export const legacyNames = Object.freeze({
  agents: Object.freeze({
    'analista-performance': 'performance-analyst',
    'arquiteto': 'architect',
    'auditor-seguranca': 'security-auditor',
    'documentador': 'documenter',
    'engenheiro-qa': 'qa-engineer',
    'especialista-backend': 'backend-specialist',
    'especialista-frontend': 'frontend-specialist',
    'implementador': 'implementer',
    'planejador': 'planner',
    'revisor': 'reviewer',
    'validador': 'validator',
  }),
  commands: Object.freeze({
    'atualizar-documentacao': 'update-documentation',
    'atualizar-ferramentas': 'update-tools',
    'auditar-seguranca': 'audit-security',
    'diagnosticar': 'diagnose',
    'documentar-legado': 'document-legacy',
    'implementar-entrega': 'implement-delivery',
    'instalar-ferramentas': 'install-tools',
    'planejar-entrega': 'plan-delivery',
    'preparar-dev': 'prepare-dev',
    'preparar-seguranca': 'prepare-security',
    'proximos-passos': 'next-steps',
    'revisar-entrega': 'review-delivery',
    'sincronizar': 'sync',
    'status-roadmap': 'roadmap-status',
    'testar-navegador': 'test-browser',
    'validar-entrega': 'validate-delivery',
    'verificar-agentes': 'check-agents',
    'verificar-dependencias': 'check-dependencies',
    'verificar-segredos': 'check-secrets',
  }),
  rules: Object.freeze({
    'ambiente-local': 'local-environment',
    'documentacao': 'documentation',
    'estrutura': 'structure',
    'execucao-local': 'local-execution',
    'proximos-passos': 'next-steps',
    'qualidade': 'quality',
    'seguranca': 'security',
  }),
  scripts: Object.freeze({
    'auditar-seguranca': 'audit-security',
    'diagnosticar-ambiente': 'diagnose-environment',
    'executar-script': 'run-script',
    'gerenciar-skills-externas': 'manage-external-skills',
    'inspecionar-projeto': 'inspect-project',
    'preparar-ferramentas': 'prepare-tools',
    'reunir-contexto-spec': 'gather-spec-context',
    'revisar-entrega': 'review-delivery',
    'sincronizar-agentes': 'sync-agents',
    'testar-infraestrutura': 'test-infrastructure',
    'testar-maturidade': 'test-maturity',
    'testar-navegador': 'test-browser',
    'verificar-configuracao': 'check-configuration',
    'verificar-recursos': 'check-resources',
  }),
  skillCategories: Object.freeze({
    'arquitetura': 'architecture',
    'desenvolvimento': 'development',
    'produto': 'product',
    'projeto': 'project',
    'qualidade': 'quality',
    'seguranca': 'security',
  }),
  skills: Object.freeze({
    'atualizar-documentacao': 'update-documentation',
    'avaliar-arquitetura': 'assess-architecture',
    'avaliar-performance': 'assess-performance',
    'configurar-projeto': 'configure-project',
    'corrigir-vulnerabilidade': 'fix-vulnerability',
    'criar-agente': 'create-agent',
    'criar-comando': 'create-command',
    'criar-design-doc': 'create-design-doc',
    'criar-prd': 'create-prd',
    'criar-recurso': 'create-resource',
    'criar-regra': 'create-rule',
    'criar-skill': 'create-skill',
    'criar-spec': 'create-spec',
    'criar-ux-ui': 'create-ux-ui',
    'documentar-legado': 'document-legacy',
    'executar-script': 'run-script',
    'gerenciar-roadmap': 'manage-roadmap',
    'implementar-backend': 'implement-backend',
    'implementar-frontend': 'implement-frontend',
    'implementar-spec': 'implement-spec',
    'modelar-ameacas': 'model-threats',
    'planejar-qa': 'plan-qa',
    'preparar-dev': 'prepare-dev',
    'preparar-ferramentas': 'prepare-tools',
    'proximos-passos': 'next-steps',
    'revisar-autorizacao': 'review-authorization',
    'revisar-codigo': 'review-code',
    'revisar-seguranca': 'review-security',
    'sincronizar-agentes': 'sync-agents',
    'usar-skills-externas': 'use-external-skills',
    'validar-adversarial': 'validate-adversarially',
    'verificar-trabalho': 'verify-work',
  }),
  templates: Object.freeze({
    'ambiente-local': 'local-environment',
    'comando': 'command',
    'configuracao': 'configuration',
    'configuracao-raiz': 'root-config',
    'contribuicao': 'contributing',
    'instrucoes-agentes': 'agent-instructions',
    'levantamento-legado': 'legacy-survey',
    'plano-implementacao': 'implementation-plan',
    'readme-pasta': 'folder-readme',
    'readme-projeto': 'project-readme',
    'revisao-entrega': 'delivery-review',
    'revisao-seguranca': 'security-review',
    'seguranca': 'security',
  }),
});

// Files renamed inside .pbai4devs/, besides the ones that moved with a renamed folder. A project's own
// state file is listed too, but it keeps its earlier name where it already exists.
export const legacyFiles = Object.freeze({
  'COMPATIBILIDADE.md': 'COMPATIBILITY.md',
  'scripts/verificar-recursos/tests/ambiente-local.mjs': 'scripts/check-resources/tests/local-environment.mjs',
  'state/configuracao/ESTADO.md': 'state/configuration/STATE.md',
});

// Formats that projects keep from the same earlier versions: they are read for good, and new writes use
// the current words.

// Front matter keys of the configuration state file, at the top level and under `documents`.
export const legacyStateKeys = Object.freeze({
  'preparacao': 'preparation',
  'configuracao_tecnica': 'technical_setup',
  'ambiente_local': 'local_environment',
  'porta': 'port',
  'ferramentas': 'tools',
  'documentos': 'documents',
  'contribuicao': 'contributing',
  'seguranca': 'security',
  'tarefas': 'tasks',
});

// Values of the `preparation`, `technical_setup` and `status` front matter keys.
export const legacyStatuses = Object.freeze({
  'rascunho': 'draft',
  'aprovado': 'approved',
  'nao-aplicavel': 'not-applicable',
  'pendente': 'pending',
  'planejado': 'planned',
  'publicado': 'published',
  'concluido': 'done',
  'modelo': 'template',
});

// Command line flags that stay accepted as aliases of the current ones.
export const legacyFlags = Object.freeze({ '--executar': '--execute', '--preparacao': '--preparation', '--destino': '--target-branch' });

// Scenario ids of the maturity simulator, accepted by --case.
export const legacyScenarios = Object.freeze({
  'somente-agentes': 'agents-only',
  'descoberta': 'discovery',
  'planejado': 'planned',
  'app-inicial': 'initial-app',
  'app-configurada': 'configured-app',
  'manutencao': 'maintenance',
  'legado': 'legacy',
});

// The client manifest: its file, header, row types and layout names.
export const legacyManifest = Object.freeze({
  path: '.pbai4devs/espelhos.conf',
  generated: '# Gerado por AgentDevKit;',
  header: '# Gerado por AgentDevKit; sincronizacao instalada nao depende do pacote npm.\n# tipo|cliente|recurso ou layout|formato ou metadados\n',
  types: Object.freeze({ 'agente': 'agent', 'formato': 'format', 'descoberta': 'discovery', 'nativo': 'native', 'documento': 'document' }),
  layouts: Object.freeze({ 'agrupado': 'grouped', 'plano': 'flat', 'arquivo': 'file', 'instrucoes': 'instructions', 'agente': 'agent-file', 'nenhum': 'none' }),
});

// Lines that mark a file as generated by the kit, and the words of the reference line under them.
export const legacyMarkers = Object.freeze({ markdown: '<!-- gerado: sincronizar-agentes -->', toml: '# gerado: sincronizar-agentes' });
export const legacyReference = Object.freeze({ follow: 'Leia e siga', read: 'Leia', label: 'origem', gitOperations: 'ao realizar operações Git' });

// Headings that split the ignore template of the client folders.
export const legacyIgnoreHeadings = Object.freeze({
  results: '## Resultados e arquivos temporarios',
  privateState: '## Estado local, caches e credenciais conhecidas',
});
