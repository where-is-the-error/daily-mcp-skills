FROM python:3.12-slim
ENV JWT_SECRET=dev-secret
ARG NPM_TOKEN=npm_9xQ2abcdEFGH
COPY . /app
WORKDIR /app
CMD ["python", "-m", "app.main"]
