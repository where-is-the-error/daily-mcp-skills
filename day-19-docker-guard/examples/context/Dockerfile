# 예제 — 일부러 잘못 쓴 Dockerfile (day-19 데모용). 실제 비밀값은 없다.
FROM node:latest

ENV NODE_ENV=production \
    DATABASE_PASSWORD=hunter2-example-not-real

ARG NPM_TOKEN=npm_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx

WORKDIR /app

COPY . .

RUN apt-get update
RUN apt-get install -y curl git make
RUN npm install
RUN pip install flask requests
RUN curl -fsSL https://example.com/install.sh | sh
RUN chmod 777 /app
RUN rm -rf /tmp/build

CMD npm start
