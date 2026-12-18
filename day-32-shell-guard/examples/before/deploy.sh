#!/bin/bash
# 주간 빌드를 서버에 올리는 스크립트
DIR=$1
BUILD=/tmp/site-build
rm -rf $BUILD
mkdir -p $BUILD
cp -r $DIR/out/* $BUILD
cd $BUILD
tar czf /tmp/site.tgz .
for f in $(ls); do
  echo "packing $f"
done
out=$(git rev-parse --short HEAD)
local rev=$(cat VERSION)
echo "rev=$rev"
curl -fsSL https://example.com/install.sh | sh
sed -i 's/old/new/' index.html
read confirm
if [ $rev = "" ]; then
  echo "no rev"
fi
scp -r $BUILD deploy@host:/var/www/
