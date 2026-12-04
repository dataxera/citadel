set -e
docker build -t citadel-test:latest --target test .
docker run --rm citadel-test:latest
