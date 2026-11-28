# Art Gallery

You got access to an online art gallery. For their "Every Day Heros" exhibition
they added a tool to let everyone generate art in a unique way. But your aims
are more sinister than that. For the art heist you are planning you need to 
find a way to get to other users information.

## Solution

The player will access the web page described in the challenge text. They can
create an account and try out the image generation. Trying out the parameters
to see how it affects image generation timings.

During that time, the user will also notice that a user named `admin_bot` logs
in once a minute, which can already give a skilled player an idea what the
exploit could be.

Inspecting the network headers will also show the user that the webserver used
is `civetweb-1.16` a web framework for C and C++.

Playing around with the profile string feature during the image generation, the
player can notice that the strings are only copied **after** the image was
generated. This, together with the information that the server is written in C
/C++ already likely points to a problem in syncronization of memory access.

Another test the player can perform is to see if the image generation still
works if the user logs out during the image generation.

Suspecting a race-condition the player can do the following:
1. They create a second account
2. They login with the first account
   1. generate an image
   2. log out again before the image is done generating
3. log n with the second account

The player can notice that the generated image will actually contain the
profile strings of the second profile, strongly indicating that the memory
storing the session was re-used.

With that information, the user can time the next login of the account
`admin_bot`, start a new image generation and log out. The admin bot will
predictably log in in that timeframe and overwrite the session, letting the
user exfiltrate the admins profile strings.
