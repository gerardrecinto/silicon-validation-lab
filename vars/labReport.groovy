// Shared library step: export run results and write checksums next to them.
def call(Map args = [:]) {
    def out = args.out ?: 'artifacts'
    sh """
        set -eu
        . ./.env
        mkdir -p ${out}
        curl -fsS http://127.0.0.1:\$WEB_PORT/api/export.csv > ${out}/results.csv
        printf 'commit=%s\\nbuild=%s\\n' "\$(git rev-parse HEAD)" "\${BUILD_NUMBER:-local}" > ${out}/manifest.txt
        cd ${out} && sha256sum results.csv manifest.txt > SHA256SUMS
    """
}
