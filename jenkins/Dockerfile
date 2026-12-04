# Jenkins controller for the delivery pipeline: Docker CLI + kubectl, plugins preinstalled.
# Docker builds run against minikube's Docker daemon (DOCKER_HOST set in docker-compose.yml), so
# built images are immediately available to the cluster. Cluster access comes from a Jenkins
# credential (secret file "kubeconfig"), never from this image or the repository.
FROM jenkins/jenkins:lts-jdk21
USER root
ARG DOCKER_VERSION=27.3.1
ARG KUBECTL_VERSION=v1.31.4
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL "https://download.docker.com/linux/static/stable/x86_64/docker-${DOCKER_VERSION}.tgz" \
       | tar -xz -C /tmp && mv /tmp/docker/docker /usr/local/bin/docker && rm -rf /tmp/docker \
    && curl -fsSLo /usr/local/bin/kubectl "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" \
    && chmod +x /usr/local/bin/kubectl
USER jenkins
COPY plugins.txt /usr/share/jenkins/ref/plugins.txt
RUN jenkins-plugin-cli --plugin-file /usr/share/jenkins/ref/plugins.txt
