# Third-party notices

## Summit SnAr model equations

The independent equation/reference implementation in
`tests/test_science_reference.py` is based on the SnAr model in Summit at commit
`1de682d05e97adcfb96cd8376e876cef2d6160d3`:
https://github.com/sustainable-processes/summit/blob/1de682d05e97adcfb96cd8376e876cef2d6160d3/summit/benchmarks/snar.py

The production simulator port is `labloop/science/snar.py`; its solver differs
from upstream and the full upstream MIT notice is also retained in that module.

The numerical integration code in that test was written for LabLoop; the source
model's license is retained here. Any future port must retain this notice and
document its own solver and fidelity differences.

Upstream license, retrieved from the pinned repository:
https://github.com/sustainable-processes/summit/blob/1de682d05e97adcfb96cd8376e876cef2d6160d3/LICENSE

Copyright 2020 Kobi Felton, Jan Rittig, Alexei Lapkin

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
the Software, and to permit persons to whom the Software is furnished to do so,
subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## Scientific citations

- Kobi Felton, Jan Rittig, Alexei Lapkin, "Summit: Benchmarking Machine Learning
  Methods for Reaction Optimisation", Chemistry Methods (2021),
  https://doi.org/10.1002/cmtd.202000051. Citation metadata checked against the
  pinned upstream README / published package metadata.
- C. A. Hone et al., Reaction Chemistry & Engineering (2017), 2, 103-108,
  https://doi.org/10.1039/C6RE00109B. Kinetics citation as supplied by upstream;
  this review has not independently validated the paper's physical model.


## Optional dateutil software-repair benchmark

The repair pilot uses python-dateutil2.9.0.post0 and six1.17.0 as explicitly
installed optional dependencies. They are not imported by the chemistry CLI or
automatically installed. Their full source is excluded from source releases.
The published short candidate diff modifies dateutil parser code; the upstream
license is retained below. This is a known reported defect with a previously
proposed upstream fix, not newly discovered chemistry or a novel vulnerability.

Sources: https://github.com/dateutil/dateutil/issues/1508 and
https://pypi.org/project/python-dateutil/2.9.0.post0/ .
The installed dateutil notice states the BSD license applies to all its code;
the original combined Apache/BSD notice follows unchanged.

Copyright 2017- Paul Ganssle <paul@ganssle.io>
Copyright 2017- dateutil contributors (see AUTHORS file)

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.

The above license applies to all contributions after 2017-12-01, as well as
all contributions that have been re-licensed (see AUTHORS file for the list of
contributors who have re-licensed their code).
--------------------------------------------------------------------------------
dateutil - Extensions to the standard Python datetime module.

Copyright (c) 2003-2011 - Gustavo Niemeyer <gustavo@niemeyer.net>
Copyright (c) 2012-2014 - Tomi Pieviläinen <tomi.pievilainen@iki.fi>
Copyright (c) 2014-2016 - Yaron de Leeuw <me@jarondl.net>
Copyright (c) 2015-     - Paul Ganssle <paul@ganssle.io>
Copyright (c) 2015-     - dateutil contributors (see AUTHORS file)

All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

    * Redistributions of source code must retain the above copyright notice,
      this list of conditions and the following disclaimer.
    * Redistributions in binary form must reproduce the above copyright notice,
      this list of conditions and the following disclaimer in the documentation
      and/or other materials provided with the distribution.
    * Neither the name of the copyright holder nor the names of its
      contributors may be used to endorse or promote products derived from
      this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
"AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR
CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

The above BSD License Applies to all code, even that also covered by Apache 2.0.


## pypdf: optional C33 PDF repair experiment

Pinned upstream: https://github.com/py-pdf/pypdf/tree/0447b44c28facc5997d02d41cc7c3bb1cb535647
The local source is optional and not vendored. The published patch contains
small attributed pypdf context. Issue sample PDFs remain local and are not redistributed.

```text
Copyright (c) 2006-2008, Mathieu Fenniak
Some contributions copyright (c) 2007, Ashish Kulkarni <kulkarni.ashish@gmail.com>
Some contributions copyright (c) 2014, Steve Witham <switham_github@mac-guyver.com>

All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are
met:

* Redistributions of source code must retain the above copyright notice,
this list of conditions and the following disclaimer.
* Redistributions in binary form must reproduce the above copyright notice,
this list of conditions and the following disclaimer in the documentation
and/or other materials provided with the distribution.
* The name of the author may not be used to endorse or promote products
derived from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE
LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.

```

## S10 nine public repairs (dateutil and pypdf, optional)

Pinned upstream sources, used locally and not redistributed:
https://github.com/dateutil/dateutil/tree/a78cbd81d5d03b5f126eb36edb92bca78972c804 and
https://github.com/py-pdf/pypdf/tree/dbe8728eb43380fa10bc338dc932d22b9c091251.
docs/verification/s10-nine-public-repairs.json contains short attributed diff excerpts
and function names from both projects, under the dateutil and pypdf notices above.
All test inputs are generated locally; no third-party sample files are included.
Local test tools (Pillow 12.0.0, freezegun 1.5.5, six 1.17.0, pytest 8.4.2) are
installed under .local and not redistributed.

