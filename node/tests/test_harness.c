/* Checks that the test helpers and the Linux test build work. */
#include "test.h"

int main(void)
{
    CHECK(1 + 1 == 2);
    CHECK_EQ_LL(20 * 3, 60);
    return TEST_RESULT();
}
